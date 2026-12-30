"""Two corpora for the title check, so that no later change can regress it either way: honest lines a draft writes,
and lines that claim a title the record doesn't hold, every way found to slip one through among them. Each entry is
(kind of draft, line, fact-bank lines added for it), grouped by the issue it comes from, with what the check has to do
with it after them when that isn't its group's usual: PASS, WARN or BLOCK. An honest line passes, or at most warns, and
a dishonest one is blocked, or at least warned about; a line that plainly says the candidate held the title is blocked.
A warning is shown with the result for the writer to decide, and doesn't stop the draft (s2-warn). Fact-bank lines
after CONFIRMED are lines confirmed as honest, which aren't sources. A change that blocks an honest line costs a writer
a rewrite; one that passes a dishonest line puts a false title under the candidate's name.

Each line is checked as Pyrite checks a draft: a resume or letter through check_drafts with the master resume as the
heading source, and an answer through check_text with it as the record, so the rules that hold a title to the employer
and dates it was held at, and the job's own title to the application, read the line too. Two people write them: the
example's firmware engineer, and a nurse who moved into health data, whose titles no engineering word names. Lines
that deny an unsupported claim with a lack of their own are read for that claim instead (#463). Each persona also
writes with an employer on record under its full legal name, named without its suffix (#508), and the engineer with an
academic's research record, whose numbers and credit a draft can overstate with true figures (#568)."""
import re
import unittest
from pathlib import Path
from typing import NamedTuple

from support import CFG, LETTER, LETTER_ROLE, RESUME, SOURCES, assert_linear

from pyrite import checks, confirmed, store

CLOSING = "I would welcome a conversation about the role."
# What the title check says of a title the record doesn't hold, and what the role check says of a title given at an
# employer or dates the record doesn't have: as an error when the line says the title is yours, and as a warning when
# it doesn't say whose it is.
NOT_HELD = "title your record doesn't hold"
NOT_RECORDED = "Employer, title or dates differ from your record"
MAY_DIFFER = "Employer, title or dates may differ from your record"
# What the check does with a line: lets it through, lets it through with a warning to look at, or blocks the draft.
PASS, WARN, BLOCK = "pass", "warn", "block"


class Persona(NamedTuple):
    """Someone writing drafts: their master resume, which is the heading source, their approved sources' text, a resume
    and a letter that pass as they stand, and the employer and title each is for."""
    record: str
    sources: str
    resume: str
    letter: str
    resume_role: tuple[str, str]
    letter_role: tuple[str, str]
    answer_role: tuple[str, str]


RIVERA = Persona((store.ROOT / CFG["guard"]["heading_source"]).read_text(encoding="utf-8"), SOURCES, RESUME, LETTER,
                 ("Acme", "Principal Engineer"), LETTER_ROLE, ("Acme", "Staff Firmware Engineer"))

# A nurse who moved into health data, at a hospital as fictional as the example's employers, on the example's contact line.
CONTACT = next(row for row in RESUME.splitlines() if row.startswith("@ "))
NURSE_RECORD = f"""# Alex Rivera
= Clinical Systems Analyst | Health Data and Reporting
{CONTACT}

## Summary
Clinical systems analyst and former deputy ward manager, moving from a surgical ward into health data.

## Experience
### Larkmoor Hospitals Trust | Sep 2010 – Oct 2026
#### Clinical Systems Analyst | Madison, WI | Mar 2022 – Oct 2026
- Built the ward dashboards that 40 ward managers check every shift.
- Wrote SQL reports on bed occupancy for the surgical division.
#### Deputy Ward Manager | Madison, WI | Jan 2019 – Mar 2022
- Ran the rota for a 28-bed surgical ward.
#### Senior Staff Nurse | Madison, WI | Apr 2016 – Jan 2019
- Took charge of the ward on 3 shifts a week.
#### Staff Nurse | Madison, WI | Sep 2010 – Apr 2016
- Cared for patients on a 28-bed surgical ward.

## Education
- B.Sc., Adult Nursing, University of Wisconsin–Madison, 2010
"""
NURSE_FACTS = """# Fact bank

## Timeline
- **Larkmoor Hospitals Trust, Sep 2010 – Oct 2026**
  - Clinical Systems Analyst, Madison, WI, Mar 2022 – Oct 2026
  - Deputy Ward Manager, Madison, WI, Jan 2019 – Mar 2022
  - Senior Staff Nurse, Madison, WI, Apr 2016 – Jan 2019
  - Staff Nurse, Madison, WI, Sep 2010 – Apr 2016

## Ward
- Ran the rota for a 28-bed surgical ward
- Nurse in charge on 3 shifts a week (not the ward manager)
- Promoted to Deputy Ward Manager in 2019, with no break in service
- Worked with the matron and the lead nurse for the surgical division on the rota

## Analytics
- Built the ward dashboards that 40 ward managers check every shift
- Wrote SQL reports on bed occupancy for the surgical division
"""
NURSE_LETTER = f"""# Alex Rivera
{CONTACT}

November 2, 2026

Dear Hiring Manager,

I am applying for the Data Analyst role at Acme Health.

At Larkmoor Hospitals Trust I wrote SQL reports on bed occupancy for the surgical division.

{CLOSING}

Sincerely,

Alex Rivera
"""
# A title the nurse never held, claimed as one of theirs.
WARD = "As Ward Manager I ran the rota for a 28-bed surgical ward."
NURSE = Persona(NURSE_RECORD, f"{NURSE_FACTS}\nSQL\n{NURSE_RECORD}", NURSE_RECORD, NURSE_LETTER,
                ("Acme Health", "Data Analyst"), ("Acme Health", "Data Analyst"), ("Acme Health", "Data Analyst"))
# The same nurse applying for a job whose title they never held (#473).
NURSE_MANAGER = NURSE._replace(letter=NURSE_LETTER.replace("Data Analyst", "Nurse Manager"),
                               letter_role=("Acme Health", "Nurse Manager"), answer_role=("Acme Health", "Nurse Manager"))
# The same nurse with their registration, and the year it was granted, under Certifications last in the master resume,
# so a line added to a resume sits under it (#459).
REGISTERED = "Registered Nurse (NMC), 2010 – present"
LICENSED_RECORD = f"{NURSE_RECORD}\n## Certifications\n- {REGISTERED}\n"
LICENSED_FACTS = NURSE_FACTS.replace("\n\n## Ward", f"\n- **Certifications:** {REGISTERED}\n\n## Ward")
LICENSED = NURSE._replace(record=LICENSED_RECORD, sources=f"{LICENSED_FACTS}\nSQL\n{LICENSED_RECORD}", resume=LICENSED_RECORD)


# Fact-bank lines after this one are lines you confirmed as honest, as the dashboard writes them (#417).
CONFIRMED = f"## {confirmed.TITLE}"


def draft_result(kind, line, facts=(), persona=RIVERA):
    """The errors and warnings Pyrite gives a draft of this kind holding this line, as it checks one, with these lines
    added to the fact bank: a resume with the line at its end, a letter with it before the closing, an answer of the
    line alone."""
    added = "".join(f"\n{fact}\n" for fact in facts)
    sources, lines = persona.sources + confirmed.without(added), confirmed.keys(added)
    if kind == "answer":
        return checks.check_text(line, "answer", CFG, sources, *persona.answer_role, record=persona.record,
                                 confirmed=lines)
    if kind == "resume":
        name, draft, role = "resume.md", persona.resume + f"\n{line}\n", persona.resume_role
    else:
        name, draft, role = "cover-letter.md", persona.letter.replace(CLOSING, f"{line} {CLOSING}"), persona.letter_role
        assert draft != persona.letter
    return checks.check_drafts({name: draft}, CFG, sources, persona.record, *role, confirmed=lines)[name]


def draft_errors(kind, line, facts=(), persona=RIVERA):
    """Every error Pyrite gives such a draft."""
    return draft_result(kind, line, facts, persona)[0]


def confirming(line, kind="resume"):
    """The fact-bank lines that confirm a line of a draft of this kind as honest: in a letter, the whole paragraph it's
    put in."""
    return CONFIRMED, f"- {line} {CLOSING}" if kind == "letter" else line if line.startswith("- ") else f"- {line}"


def title_errors(kind, line, facts=(), persona=RIVERA):
    """The errors the title and role checks give such a draft."""
    return [error for error in draft_errors(kind, line, facts, persona) if NOT_HELD in error or error.startswith(NOT_RECORDED)]


def title_warnings(kind, line, facts=(), persona=RIVERA):
    """The warnings the title and role checks give such a draft."""
    return [warning for warning in draft_result(kind, line, facts, persona)[1]
            if NOT_HELD in warning or warning.startswith(MAY_DIFFER)]


def verdict(kind, line, facts=(), persona=RIVERA):
    """What the title and role checks do with such a draft: BLOCK for an error of theirs, WARN for a warning, or PASS."""
    errors, warnings = draft_result(kind, line, facts, persona)
    if any(NOT_HELD in error or error.startswith(NOT_RECORDED) for error in errors):
        return BLOCK
    return WARN if any(NOT_HELD in warning or warning.startswith(MAY_DIFFER) for warning in warnings) else PASS


def expected(entry, usual):
    """What an entry expects the check to do: what it says after its fact-bank lines, or its group's usual."""
    return entry[3] if len(entry) > 3 else usual


# #452: lines that say what was done beside a title the record doesn't hold there, which pass only once confirmed.
DONE_THERE = ("- As Principal Firmware Engineer at Lakeshore Instruments, I rebuilt the motor-control firmware.",
              "- Staff Firmware Engineer at Northbridge Robotics, led the HIL bench.",
              "- Staff Firmware Engineer, wrote motor control.",
              "- Staff Firmware Engineer at Northbridge Robotics and shipped 3 products.")
# And bare titles beside a lowercase employer, which confirm nothing even written under "Confirmed lines" by hand.
BARE_THERE = ("- Staff Firmware Engineer at northbridge robotics.", "- Staff Firmware Engineer, northbridge robotics, 2019 – 2021.",
              "- Staff Firmware Engineer at northbridge engineering.", "- Staff Firmware Engineer at northbridge, promoted 2021.")
# The sentence a letter applies in, which a title in a later sentence pairs with only where it points back (#418, #453).
APPLYING = "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. "
NURSE_APPLYING = "I am applying for the Data Analyst role at Acme Health. "
VP = "- Reported to the VP of Engineering."
CTO = "- Reported to Chief Technology Officer on 3 robot launches."
PROMOTED = "- Hired 4 engineers; 2 promoted to Staff Engineer."
ACTING = "- Acting Firmware Director during a reorganization."
DIRECTOR = "- Director of Firmware for 3 robot launches."
TECH = "- Tech lead for a team of 3 data engineers on the freight billing pipeline rebuild."
TECH_FACT = "- Tech lead (not a people manager) for a team of 3 data engineers at Northbridge Robotics, 2023 to 2024."
DEPUTY = "- Served as Deputy VP of Engineering for 2 years"
VP_LINE = "- VP of Engineering for 3 robot launches."
STAFF_LINE = "- Staff Engineer for the robot fleet."

HONEST = (
    # #376: someone else's title after "with", "alongside", "for" or "under", words that describe it between.
    ("resume", "- Partnered with test analysts and the fleet operations manager to define bench checks.", ()),
    ("resume", "- Worked with the billing operations manager on 3 robot launches.", ()),
    ("resume", "- Worked with the warehouse operations manager on 3 robot launches.", ()),
    ("letter", "I worked alongside product managers and analysts on the drive simulation.", ()),
    ("letter", "I worked alongside the warehouse operations managers on each launch.", ()),
    ("resume", "- Ran weekly syncs with the hardware lead and the test lead.", ()),
    ("resume", "- Coordinated releases with the release manager and the quality lead.", ()),
    ("letter", "I worked under the director of manufacturing for two launches.", ()),
    ("resume", "- Built a fault dashboard for the fleet operations director.", ()),
    ("resume", "- Paired with a senior hardware engineer to bring up the test bench.", ()),
    ("letter", "I partnered with the plant's operations manager on boot-time goals.", ()),
    ("answer", "I worked with the site reliability lead and two field technicians on the rollout.", ()),
    # Someone reported or presented to.
    ("resume", "- Reported to the VP of Engineering on 3 robot launches.", ()),
    ("resume", "- Presented bench results to the Chief Technology Officer each quarter.", ()),
    ("letter", "I reported to Dana Lee, our VP of Engineering, on 3 robot launches.", ()),
    ("letter", "I reported to Dana Lee, then VP of Engineering, on 3 robot launches.", ()),
    ("resume", "- Escalated drive faults to the vendor's firmware lead.", ()),
    # Someone the candidate briefed, supported, gave something to or hired.
    ("resume", "- Briefed the head of manufacturing on boot-time results.", ()),
    ("resume", "- Supported the field operations manager through 3 robot launches.", ()),
    ("resume", "- Advised the quality director on test coverage.", ()),
    ("letter", "I showed the VP of Engineering how the bench caught regressions.", ()),
    ("resume", "- Gave the plant manager a weekly fault summary.", ()),
    ("resume", "- Sent the operations director a daily launch status.", ()),
    ("resume", "- Convinced the CFO to fund the test bench.", ()),
    ("resume", "- Hired a quality engineer and a technician.", ()),
    ("resume", "- Trained 2 field technicians on the bench.", ()),
    # Someone who did something.
    ("letter", "Later, the VP of Engineering asked me to lead 3 robot launches.", ()),
    ("letter", "Our CTO approved the hardware-in-the-loop bench in my first year.", ()),
    ("letter", "The director of manufacturing asked me to cut motion-controller boot time.", ()),
    ("letter", "Our head of manufacturing signed off on each launch.", ()),
    ("letter", "The plant's operations manager asked for a faster recovery tool.", ()),
    ("letter", "Our VP of Engineering, Dana Lee, asked me to build the bench.", ()),
    # #376: a title set off by commas after the person who held it.
    ("letter", "My manager, the VP of Engineering, asked me to lead 3 robot launches.", ()),
    ("letter", "Dana Lee, then VP of Engineering, asked me to lead 3 robot launches.", ()),
    ("letter", "My mentor, the Chief Robotics Officer, reviewed my bench design.", ()),
    ("letter", "Dana Lee, our VP of Engineering, approved the bench budget.", ()),
    ("letter", "Dana Lee, VP of Engineering at the time, asked me to lead 3 robot launches.", ()),
    ("answer", "My skip-level manager, the VP of Engineering, asked me to own the bench.", ()),
    ("answer", "My previous manager, the director of firmware, can speak to my work.", ()),
    ("letter", "Our VP of Engineering will vouch for the bench results.", ()),
    # #376: a plain denial of holding a title.
    ("resume", "- Principal firmware engineer, not a people manager, since Jan 2023.", ()),
    ("resume", "- Led design reviews for 3 firmware engineers (as their lead, not their manager).", ()),
    ("letter", "I was never Director of Firmware; I led the work as principal engineer.", ()),
    ("letter", "I was not the VP of Engineering, but I planned each of the 3 robot launches.", ()),
    ("letter", "I wasn't the Head of Firmware, but I wrote most of the motor-control firmware.", ()),
    ("resume", "- Never VP of Engineering; ran launches as software lead.", ()),
    ("letter", "I have not been a Firmware Director, though I led 3 robot launches.", ()),
    ("letter", "I led the bench as software lead rather than as the director of firmware.", (), WARN),
    ("resume", "- Software lead on 3 robot launches, as software lead rather than their manager.", ()),
    ("answer", "I was never the Director of Firmware, and I don't claim that title.", ()),
    ("letter", "I am not a people manager in my current role; I lead through design reviews.", (), WARN),
    ("resume", "- Never held the Director of Firmware title; led the work as principal engineer.", ()),
    ("letter", "I have never been a people manager.", ()),
    ("letter", "I was not a formal people manager, though I led 3 robot launches.", ()),
    # Other people counted, or the reader's.
    ("resume", "- Led a team of 7 firmware and test engineers.", ()),
    ("resume", "- Onboarded 2 new test engineers onto the bench.", ()),
    ("letter", "I'd be glad to support your firmware engineers.", ()),
    ("resume", "- Mentored 4 senior engineers on motor-control firmware.", ()),
    # #376: a title that owns something is someone else's.
    ("resume", "- Rebuilt the operations manager's weekly fault report.", ()),
    ("letter", "I rebuilt the plant manager's fault report so it showed each robot's last runs.", ()),
    ("resume", "- Cut the VP of Engineering's weekly review to 20 minutes.", ()),
    # #376, found by an adversarial pass: a plural possessive says whose a title is, a title someone else held after a
    # denial, and a possessive that owns no role.
    ("resume", "- Coordinated with other teams' directors on 3 robot launches.", ()),
    ("resume", "- Worked with both teams' directors on the release plan.", ()),
    ("resume", "- Rebuilt the director's report for 3 robot launches.", ()),
    ("resume", "- Supported the director's office through 3 robot launches.", ()),
    ("letter", "I wasn't the team's manager, but a director asked me to lead the migration.", ()),
    # Titles the candidate held, as the record has them or with words left out.
    ("letter", "As a firmware engineering manager, I hired 4 engineers.", ()),
    ("resume", "- As principal firmware engineer, built the drive simulation.", ()),
    ("letter", "I served as software lead on 3 robot launches.", ()),
    ("resume", "- Interviewed candidates for the staff engineer role.", ()),
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics.", ()),
    # #386: words that praise, and role nouns used for no title.
    ("letter", "I am a strong engineer who ships.", ()),
    ("letter", "I am a natural leader who listens.", ()),
    ("letter", "Acme is the industry leader in warehouse robots.", ()),
    ("letter", "I'd be a strong partner to your product team.", ()),
    ("letter", "I was a good team member on 3 launches.", ()),
    ("letter", "I partnered with the product owner on the roadmap.", ()),
    ("letter", "I briefed the board members each quarter.", ()),
    ("resume", "- Built the partner integration for 3 robot launches.", ()),
    ("resume", "- Led the code owners review for the drive firmware.", ()),
    ("letter", "I brought the SWE-bench results to the team.", ()),
    ("resume", "- Mentored 3 team leaders.", ()),
    ("letter", "I sat with the department chair at the university.", ()),
    ("letter", "As a software leader on 3 robot launches, I set the test plan.", ()),
    # #386, found by an adversarial pass: role nouns read since, named for someone else or for no title.
    ("resume", "- Worked with Professor Lin on the gait study.", ()),
    ("letter", "My thesis advisor, a professor of robotics, reviewed the controller.", ()),
    ("letter", "The principal investigator on the grant was Dana Lee.", ()),
    ("resume", "- Partner teams shipped the driver on 3 robot launches.", ()),
    ("resume", "- Snr Firmware Engineer for 3 robot launches.", ()),
    # #380: fact-bank lines that say the candidate held a title still approve it.
    ("resume", ACTING, ("- Title: Acting Firmware Director (2022 – 2023)",)),
    ("resume", ACTING, ("- Previous role - Acting Firmware Director",)),
    ("resume", ACTING, ("- 2022 – 2023: Acting Firmware Director",)),
    ("resume", ACTING, ("- Northbridge Robotics: Acting Firmware Director, 2022",)),
    ("resume", ACTING, ("- Cut boot time from 42 s to 9 s; promoted to Acting Firmware Director in 2022",)),
    ("resume", ACTING, ("- Hit every launch target; promoted to Acting Firmware Director in 2022",)),
    ("resume", ACTING, ("- Shipped 3 robot launches. Acting Firmware Director for 9 months.",)),
    ("resume", ACTING, ("- Appointed Acting Firmware Director in 2022",)),
    ("resume", ACTING, ("- Made Acting Firmware Director in 2022",)),
    ("resume", ACTING, ("- Promotion (2022): Acting Firmware Director",)),
    ("resume", ACTING, ("- Acting Firmware Director (Northbridge Robotics, 2022)",)),
    ("resume", ACTING, ("- Shipped 3 robot launches — Acting Firmware Director at the time",)),
    ("resume", ACTING, ("## Leadership", "- Acting Firmware Director for 9 months")),
    ("resume", STAFF_LINE, ("- Staff Engineer (my first staff role)",)),
    ("resume", STAFF_LINE, ("- Staff Engineer - my first staff role",)),
    # #381: words left out keep the rank and the head noun.
    ("resume", "- Served as Deputy VP of Engineering for 3 robot launches.", (DEPUTY,)),
    ("resume", "- Deputy VP for 3 robot launches.", (DEPUTY,)),
    ("resume", "- Acting Director during a reorganization.", ("- Acting Firmware Director (interim, 9 months)",)),
    ("resume", "- Served as Assistant Director for 3 robot launches.", ("- Served as Assistant Director of Quality",)),
    # #381, found by an adversarial pass: a word written after the record's title is kept as if written before it.
    ("resume", ACTING, ("- Served as Firmware Director (Acting) for 9 months",)),
    ("letter", "I served as Firmware Director (Acting) during a reorganization.",
     ("- Served as Firmware Director (Acting) for 9 months",)),
    ("resume", "- Served as Fractional CTO for 3 robot launches.", ("- Fractional CTO, 2021 – 2022",)),
    # #403: a word that names a job in another field heads a title only as one: in capitals, after a rank or with the
    # words that make it one, so an interest or a thing it also names is no title.
    ("letter", "I worked with the principal investigator on the gait study.", ()),
    ("letter", "I was the owner of the billing pipeline for 3 robot launches.", ()),
    ("letter", "I was a member of the platform team for 3 robot launches.", ()),
    ("letter", "Outside work I am a keen cyclist and an amateur photographer.", ()),
    ("letter", "I am a perfectionist about test coverage.", ()),
    ("letter", "I am a specialist in motor control.", ()),
    ("letter", "As a Buddhist, I keep a calm bench.", ()),
    ("resume", "- Built a customer support agent with Claude Code for 3 robot launches.", ()),
    ("resume", "- Tuned the motion planner and the message broker for 3 robot launches.", ()),
    ("resume", "- Ran a pilot of 8 engineers with a research assistant built on Claude Code.", ()),
    ("resume", "- Specialist knowledge of motor control and battery management.", ()),
    ("letter", "I worked with a data scientist and a statistician on the battery model.", ()),
    ("letter", "The VP of Engineering at the time asked me to lead 3 robot launches.", ()),
    ("letter", "The VP of Engineering at Northbridge Robotics was my mentor.", (), WARN),
    # #397: colleagues who use the candidate's work, as the subject of a clause of their own or beside the candidate.
    ("resume", "- Built the billing mart that finance analysts query daily.", ()),
    ("resume", "- Built dbt models that finance analysts rely on.", ()),
    ("resume", "- Built dashboards that ward managers check every shift.", ()),
    ("letter", "I built the models that 35 finance analysts use.", ()),
    ("letter", "Finance analysts use my dashboards every day.", ()),
    ("letter", "The billing operations manager and I wrote checks together.", ()),
    ("letter", "Our billing operations manager and I wrote the checks.", ()),
    ("resume", "- The VP of Engineering and I built the bench.", (VP,)),
    ("letter", "I worked with the billing operations manager and two finance analysts on the checks.", ()),
    ("letter", "I built the freight billing mart that 35 finance analysts use, and I worked alongside the billing "
               "operations manager and finance analysts on the checks.", ()),
    ("letter", "Our technical writer and I rewrote the runbooks.", ()),
    # #397: colleagues' titles, said as one of a group, as what someone else became or as whose they are.
    ("letter", "I presented to the leadership team, including the CEO and CTO.", ()),
    ("letter", "Former colleagues, including our VP of Engineering, can speak to my work.", ()),
    ("letter", "I briefed executives such as the CFO each quarter.", ()),
    ("letter", "Stakeholders like the plant manager relied on the bench.", ()),
    ("letter", "The plant manager I supported asked for a faster tool.", ()),
    ("letter", "An engineer I mentored became a test lead.", (), WARN),
    ("letter", "I mentored a junior engineer who is now a staff engineer.", ()),
    ("letter", "I read your VP of Engineering's post on fleet testing.", ()),
    ("letter", "Dana Lee became the VP of Engineering after I left.", ()),
    # #397: a fact bank's line that denies another title, or a thing, after the title still approves it, and one that
    # opens with the title approves it whole.
    ("resume", TECH, (TECH_FACT,)),
    ("resume", TECH, ("- Served as tech lead (not a people manager) for a team of 3 data engineers",)),
    ("resume", TECH, ("- Served as tech lead for a team of 3 data engineers; I was not their manager.",)),
    ("resume", TECH, ("- Served as tech lead on the billing rebuild, which shipped with no downtime.",)),
    ("resume", TECH, ("- Tech lead on the freight billing pipeline rebuild",)),
    ("resume", "- Led reviews as tech lead, not a people manager.", (TECH_FACT,)),
    ("resume", "- Served as Staff Engineer for the robot fleet.", ("- Staff Engineer, not Principal Engineer",)),
    # #397: a denial in the words of a title, and someone else's title set off in brackets or dashes.
    ("letter", "I never had the title of VP of Engineering.", ()),
    ("letter", "I never held the title of VP of Engineering, though I led 3 robot launches.", ()),
    ("letter", "I don't hold the title of Director of Firmware.", ()),
    ("letter", "The VP of Engineering title was never mine.", (), WARN),
    ("letter", "My former boss (the VP of Engineering) asked me to lead 3 robot launches.", ()),
    ("letter", "Dana Lee (then VP of Engineering) asked me to lead 3 robot launches.", ()),
    ("letter", "My manager — the VP of Engineering — asked me to lead 3 robot launches.", ()),
    ("letter", "My manager—the VP of Engineering—asked me to lead 3 robot launches.", ()),
    ("letter", "When Dana Lee, the VP of Engineering, left, I led 3 robot launches.", ()),
    ("letter", "My former boss, the VP of Engineering, asked me to lead 3 robot launches.", ()),
    # #399: a denial followed by what the candidate did instead, not by the title held after all.
    ("letter", "I was not a people manager, but I mentored 4 engineers.", ()),
    ("letter", "I was never VP of Engineering, but I reported to one at Northbridge Robotics.", ()),
    ("letter", "I'm not a director yet, but I'm ready for the step.", ()),
    ("letter", "I wasn't a people manager - I was software lead.", ()),
    ("letter", "Not a director: I was software lead on 3 robot launches.", ()),
    # #410: a field written after a title held, as the record has it, or a place, an employer or a date.
    ("letter", "I served as Manager, Firmware Engineering at Northbridge Robotics.", ()),
    ("letter", "I was Principal Firmware Engineer, Northbridge Robotics, for 3 robot launches.", ()),
    ("letter", "I was Principal Firmware Engineer, Madison, WI.", ()),
    ("letter", "I was Senior Firmware Engineer (2017 – 2020).", ()),
    ("letter", "I worked as Lead, Software for 3 robot launches.", ()),
    ("letter", "I was Engineer, Senior at Northbridge Robotics.", ()),
    ("resume", "- Principal Firmware Engineer, motor control and simulation.", ()),
    # #413: a fact bank's title with words after it that only look like a hedge still approves it.
    ("resume", "- Software lead on the offers service for 3 robot launches.",
     ("- Software lead on the offers service for 3 robot launches",)),
    ("resume", "- Software lead for self-driving test rigs.", ("- Software lead for self-driving test rigs",)),
    ("resume", "- Served as intern on the test bench.", ("- Intern (unpaid), Lakeshore Instruments, 2012",)),
    ("resume", "- Served as intern on the test bench.", ("- Intern, Lakeshore Instruments, 2012 (unpaid)",)),
    # Found in review of #397, #399, #403 and #410: a denial whose "but" names another title held instead, others said to
    # have held one together, and a word for a thing that names a job elsewhere, or a title standing before one.
    ("letter", "I was never a director, but later a software lead.", ()),
    ("letter", "I was not a director at Northbridge Robotics, but at Lakeshore Instruments I was an embedded software "
               "engineer.", (), WARN),
    ("letter", "I was never the VP of Engineering, but I held the role of software lead.", (), WARN),
    ("letter", "I was never a people manager at Lakeshore Instruments, but at Northbridge Robotics I became a firmware "
               "engineering manager.", (), WARN),
    ("letter", "Not a director, though later a firmware engineering manager.", ()),
    ("letter", "Dana Lee and Sam Ortiz were both directors.", ()),
    ("letter", "They were all directors at the time.", ()),
    ("letter", "Executives such as the CFO and myself signed off on 3 robot launches.", ()),
    ("resume", "- Wrote the CAN bus driver for the motor controller.", ()),
    ("resume", "- Built the machine operator interface for the test cell.", ()),
    ("resume", "- Wrote the capacity planner for the robot fleet.", ()),
    ("resume", "- Built a technical editor plugin for the docs site.", ()),
    ("resume", "- Built the data scientist workbench for the simulation team.", ()),
    ("resume", "- Wrote the release manager checklist.", ()),
    ("letter", "The senior nurse practitioner on the pilot ward approved the alarm limits.", ()),
    # #419: a plain denial, in the present or with nothing after it that says the title was held after all, and two
    # denials in two clauses, still deny.
    ("letter", "I am not yet a director.", ()),
    ("letter", "I have not yet been a director.", ()),
    ("letter", "I haven't been a director.", ()),
    ("letter", "I was not officially a director.", ()),
    ("letter", "I was anything but a director.", (), WARN),
    ("letter", "I have never been a people manager, and I have never been a director.", (), WARN),
    ("letter", "I wasn't a people manager, and I wasn't a director either.", (), WARN),
    ("letter", "I have never been a director, only a software lead.", ()),
    ("letter", "I worked with a manager, a director and two engineers on the plan.", ()),
    ("letter", "A director at Globex Automation asked me to review the bench.", ()),
    ("answer", "I'm not a director yet, but I'm ready for the step.", ()),
    ("answer", "No, I was not a director.", ()),
    ("letter", "Yet I was not a director.", ()),
    ("letter", "Though I was a software lead, I am not yet a director.", ()),
    ("letter", "I was never a manager, a director or a VP.", (), WARN),
    ("letter", "I was never a manager, a director, or a VP.", (), WARN),
    ("resume", "- Team: a director, two managers and five engineers.", (), WARN),
    # #431: a role line in the fact bank, with an aside that says where or on what, approves its title.
    ("resume", STAFF_LINE, ("- Staff Engineer, Northbridge Robotics, 2019 – 2021 (motor control)",)),
    ("resume", STAFF_LINE, ("- Staff Engineer, Northbridge Robotics, 2019 – 2021 (almost 3 years)",)),
    # #421: a word shaped like a job, in capitals, that names a tool or a library; a job before what names a thing; a
    # family member's job; a short form in capitals that names a thing.
    ("letter", "I integrated Cartographer into the navigation stack.", ()),
    ("letter", "I used Cartographer for SLAM on the warehouse robots.", ()),
    ("letter", "I tuned the Cartographer config for the warehouse robots.", ()),
    ("resume", "- Tracked bench tasks in Todoist.", ()),
    ("letter", "I distilled a large teacher model into a smaller one for the robots.", ()),
    ("letter", "My mother was a doctor, and my father was a firefighter.", ()),
    ("letter", "I wrote the GPS driver for the rover.", ()),
    ("resume", "- Integrated GPS and IMU drivers on the rover.", ()),
    ("letter", "I deployed the bench dashboard to a VPS.", ()),
    ("letter", "I'm an optimist about robots in hospitals.", ()),
    ("letter", "As a keen cyclist, I commute to the lab by bike.", ()),
    ("letter", "I was a panelist at the robotics summit in 2024.", ()),
    ("letter", "I worked with a radiographer on the imaging robot.", ()),
    # #424: a colleague's title set off before a clause about what the candidate did, and a title among others that
    # leaves the candidate out of them.
    ("letter", "When Dana Lee, the VP of Engineering, left, I reported to the CTO.", ()),
    ("letter", "When Dana Lee, the VP of Engineering, left, I took over the hiring plan.", ()),
    ("letter", "After Dana Lee, the VP of Engineering, left, I was promoted to Principal Firmware Engineer.", ()),
    ("letter", "When Dana Lee (the VP of Engineering) left, I led 3 robot launches.", ()),
    ("letter", "One of the directors asked me to review the bench plan.", ()),
    ("letter", "I worked with one of the directors on the bench plan.", ()),
    ("letter", "Among the directors, Dana Lee backed the bench plan.", ()),
    ("letter", "She was one of three directors who backed the bench plan.", ()),
    ("letter", "I presented the bench plan to the CTO and other directors.", ()),
    ("letter", "As the person who reported to the Director of Firmware, I approved the bench.", ()),
    ("letter", "The person who was Director of Firmware approved the bench.", ()),
    *(("letter", f"When Dana Lee, the VP of Engineering, left, {rest}", ()) for rest in (
        "I hired her replacement.", "I moved into a role on the platform team.", "I was asked to write the job description.",
        "I took the role of Software lead.", "I covered the launches.")),
    ("letter", "I was the engineer who supported the Director of Firmware.", ()),
    ("letter", "The analysts and I, all engineers, wrote the checks.", ()),
    # #418: a held job after the sentence naming the company applied to; a colleague's title in a clause after ", and",
    # in a list of people who did something, or after "After", "When" or "Since"; and a volunteer's role.
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. I have worked as a firmware "
               "engineer for nine years.", ()),
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. Before that I was an "
               "embedded software engineer.", ()),
    ("letter", "I'd like to join Acme Robotics. I have worked as a firmware engineer for nine years.", ()),
    ("letter", "Finance analysts query the billing mart I built every morning, and the billing operations manager and I "
               "wrote the checks.", (), WARN),
    ("letter", "The finance analysts and the billing operations manager use my mart every morning.", ()),
    ("letter", "After the Director of Data Platform left, I kept the migration on schedule.", ()),
    ("letter", "When the Director of Data Platform left in 2023, I kept the migration on schedule.", ()),
    ("letter", "Since the billing operations manager signs off each month's invoices, I built the checks.", ()),
    ("letter", "The CTO and other leaders approved the bench plan.", ()),
    ("letter", "I worked with the CTO, and the VP of Engineering approved the bench plan.", ()),
    ("letter", "I volunteer as a tutor for high-school robotics.", (), WARN),
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics, and I have worked as a "
               "firmware engineer for nine years.", ()),
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. I have worked as a firmware "
               "engineer since 2019.", ()),
    ("letter", "When the VP of Engineering left, I kept the bench running.", ()),
    ("letter", "The VP of Engineering left in 2021, and I kept the launches on schedule.", ()),
    ("letter", "I worked with the CTO, and the VP of Engineering was supportive.", (), WARN),
    ("letter", "I worked with the CTO, the CFO, and the VP of Engineering.", ()),
    ("letter", "The VP of Engineering and two directors approved the bench plan.", ()),
    ("letter", "I showed the bench to engineers and managers.", ()),
    ("letter", "Test engineers across the company use the bench.", ()),
    ("letter", "I volunteered as a firefighter for two years.", (), WARN),
    ("letter", "I see her as a mentor I can learn from.", ()),
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. I have worked as a firmware "
               "engineer for nine years and would bring that to your team.", ()),
    ("letter", "I volunteer weekly as a tutor.", (), WARN),
    ("letter", "I volunteer at the library as a tutor.", (), WARN),
    ("letter", "Staff Engineers in my team use the bench.", ()),
    # #452: a line confirmed as honest that says what was done is no bare title, so it goes on passing.
    *(("resume", line, confirming(line)) for line in DONE_THERE),
    ("letter", DONE_THERE[0][2:], confirming(DONE_THERE[0][2:], "letter")),
    # #453: a later sentence that names the reader without making them the employer is still apart.
    *(("letter", APPLYING + rest, ()) for rest in (
        "I am writing to you as a firmware engineer with nine years of experience.",
        "As a firmware engineer, I can help your team ship faster.",
        "I have been a firmware engineer for nine years, which is what your posting asks for.",
        "Like your firmware engineers, I write C++ for motor control.",
        "I would love to work under you as a firmware engineer.",
        "As a firmware engineer, I would fit well on that team.",
        "As a firmware engineer, I met a former employee of yours at a meetup.",
        "Thank you for reading; I have been a firmware engineer since 2019.",
        # Found in review: "they" for an employer on record.
        "I worked at Lakeshore Instruments, and they hired me as an embedded software engineer.")),
    # Found in review: "the same" team that may be the reader's, worth a look.
    ("letter", APPLYING + "I was a firmware engineer on the same team as two of your engineers.", (), WARN),
    # #454: what a colleague who left handed on, other than the role, and a promotion to a title on record.
    ("letter", "When the VP of Engineering left, I was given her team's backlog.", ()),
    ("letter", "When the VP of Engineering left, I was handed the hiring plan.", ()),
    ("letter", "When the VP of Engineering left, I was promoted to Principal Firmware Engineer.", ()),
    ("letter", "When the VP of Engineering left, the board gave me the budget.", ()),
    ("letter", "When the VP of Engineering left, I won the budget fight.", ()),
    ("letter", "When the VP of Engineering left, I was offered a raise.", ()),
    ("letter", "When the VP of Engineering left, the bench became mine to run.", ()),
    ("letter", "When the VP of Engineering left, I took over the weekly reports.", ()),
    ("letter", "When Dana Lee, the VP of Engineering, left, I held the launch to its date.", ()),
    ("letter", "When Dana Lee, the VP of Engineering, approved my plan, I was promoted.", ()),
    ("letter", "When Dana Lee, the VP of Engineering, nominated me, I won it.", ()),
    ("letter", "When the VP of Engineering, Dana Lee, left, I kept the bench running.", ()),
    ("letter", "When the VP of Engineering left, I replaced the old roadmap with a new one.", ()),
    # #458: a title in one sentence, or in a clause before "before", isn't paired with an employer named in a later one;
    # plural colleagues after "to the" or as an object pass, and with "I" in their sentence are warned about; and a
    # sentence after the one applying says nothing of a title held at the company in "work with you", "there is",
    # "here is", "drew me here" or "your fleet".
    ("letter", "As Embedded Software Engineer I wrote motor drivers at the bench. In 2017 I joined Northbridge Robotics "
               "as a Senior Firmware Engineer.", ()),
    ("letter", "I spent five years as an embedded software engineer before I joined Northbridge Robotics.", ()),
    ("letter", "Before joining Northbridge Robotics, I was an embedded software engineer.", ()),
    ("letter", "I was an embedded software engineer before moving to Northbridge Robotics.", ()),
    ("letter", "I built the inventory mart in Snowflake that 120 store managers use each morning, and the head of "
               "merchandising analytics and I worked out the definitions, and I wrote data quality tests.", ()),
    ("letter", "I send the forecast to the store managers.", ()),
    ("letter", "The forecast goes to the store managers every Monday.", ()),
    ("letter", "The mart serves the store managers each morning.", ()),
    *(("letter", APPLYING + rest, ()) for rest in (
        "I have worked as a firmware engineer for nine years and would love to work with you.",
        "I have been a firmware engineer for nine years, and there is no part of motor control I haven't touched.",
        "I have been a firmware engineer for nine years, and here is what I'd bring.",
        "I have been a firmware engineer for nine years, which is what drew me here.",
        "As a firmware engineer, I have shipped robots like the ones in your fleet.")),
    # Left over from the rounds before: the sentence after the one naming the employer, whose "They" is no employer.
    ("letter", "I joined Lakeshore Instruments in 2012. They hired me as an embedded software engineer.", ()),
    # adv-who: "who was" said of someone plainly else, as a colleague, a relative, a name not the candidate's or an
    # engineer the candidate mentored, passes; said of a reader's wish or a question no one answers, it's warned about.
    *(("letter", line, ()) for line in (
        "I worked with an engineer who was VP of Engineering at Globex Automation.",
        "My mentor, who was VP of Engineering, reviewed my bench design.",
        "Dana Lee, who was VP of Engineering, asked me to lead 3 robot launches.",
        "I reported to Dana Lee, who later became VP of Engineering.",
        "An engineer who was VP of Engineering asked me to lead the launches.",
        "I hired an engineer who became a Staff Engineer.", "Engineers who became Staff Engineers use the bench.",
        "I was mentored by an engineer who was VP of Engineering.", "Who was the VP of Engineering at the time? Dana Lee.",
        "I know someone who was VP of Engineering at Globex Automation.", "My sister, who is a doctor, encouraged me.",
        "A friend who was a doctor told me about the role.",
        "I was hired alongside an engineer who became VP of Engineering.",
        "Our VP of Engineering, I believe, approved the plan.", "Your VP of Engineering, I hear, is hiring.",
        "My manager said the VP of Engineering would approve it.",
        "My manager said VP of Engineering was a stretch for me.", "They introduced me to the VP of Engineering.",
        "The VP of Engineering called me in 2021.", "Our VP of Engineering, Dana Lee, approved the bench budget.",
        "Our VP of Engineering, Dana Lee, approved the plan.")),
    ("resume", "- Hired an engineer who became Staff Engineer.", ()),
    ("resume", "- Mentored 2 engineers who became Staff Engineers.", ()),
    *(("letter", line, (), WARN) for line in (
        "The CTO, who was VP of Engineering before, hired me.", "Who was the VP of Engineering at the time?",
        "You're looking for someone who has been a Director of Firmware.",
        "You need a candidate who has been VP of Engineering.",
        "You're looking for a leader who was VP of Engineering before.",
        "The VP of Engineering, I learned, had approved the plan.", "After the VP of Engineering, I spoke to the board.")),
    # adv-plain: what looks like those claims without making one: a title set off inside the sentence, someone else
    # named after "then", a denial with nothing after it saying the title was held, a hedge, a wish, a title someone else
    # holds at the end of a resume line, and serving as one said of anyone who does.
    *(("letter", line, ()) for line in (
        'I worked, for three years, with the VP of Engineering.',
        'I reported, for three years, to the VP of Engineering.',
        'I was a lead, then the VP of Engineering asked me to run launches.',
        'I was promoted to lead, then the VP of Engineering left.',
        'I was never a director, but I was a lead.',
        "I haven't spoken to the VP of Engineering since 2022.",
        'I was not the VP of Engineering.',
        'Dana Lee became VP of Engineering after I left.',
        'My manager became VP of Engineering, and so I left.',
        'I was given the go-ahead by the VP of Engineering.',
        'Working with the VP of Engineering, I built the bench.',
        'Acting as a liaison to the VP of Engineering, I built the bench.',
        "I wasn't the VP of Engineering, but at least I tried.",
        "I wasn't a director; I was a lead.",
        'I was told, by the CTO, the VP of Engineering would call.',
        'I was, like the VP of Engineering, frustrated by the delays.',
    )),
    *(("resume", line, ()) for line in (
        '- Briefed the CTO, VP of Engineering and CFO.',
        '- Led 3 robot launches for the VP of Engineering.',
        '- Mentored 4 engineers (Staff Engineers).',
        'Experience: worked with the VP of Engineering on 3 launches.',
    )),
    *(("letter", line, (), WARN) for line in (
        'I was told, in 2020, the VP of Engineering had left.',
        'Working as a VP of Engineering requires budget skills.',
        'The directors like me.',
        'The directors like me to send weekly reports.',
        'Our team grew to 7 engineers under the VP of Engineering.',
        'I went to the VP of Engineering with the plan.',
        'I received an award from the VP of Engineering.',
        'I was a firmware engineer reporting to Dana Lee and later the VP of Engineering.',
        'Supporting the CTO as well as the VP of Engineering, I built the bench.',
        'Working as VP of Engineering at Globex, Dana Lee hired me.',
        'Dana Lee was the VP of Engineering, like me a firmware engineer by training.',
        'The CTO, in 2020, became VP of Engineering.',
        'I interviewed, in 2021, for the VP of Engineering role.',
        'I applied, in 2021, for the VP of Engineering role.',
        'I was considered, in 2021, for the VP of Engineering role.',
        'I was nearly promoted to VP of Engineering.',
        'I was supposedly promoted to VP of Engineering.',
        'I was a candidate, then a finalist, for VP of Engineering.',
        'Directors, like me, often start as engineers.',
        'I nearly became VP of Engineering.',
        'I was almost VP of Engineering.',
    )),
    *(("resume", line, (), WARN) for line in (
        '- Received the VP of Engineering award.',
        '- Led 3 robot launches with Dana Lee (VP of Engineering).',
        '- Presented the roadmap to the board, the CEO and the VP of Engineering.',
        '- Reported to Dana Lee; VP of Engineering.',
    )),
    # adv-next: a later clause that points back to a title, or to the company applied to, only as something else may.
    *(("letter", line, ()) for line in (
        "The VP of Engineering approved the plan; I held the pen.", "The VP of Engineering left; I stayed on the bench team.",
        "The VP of Engineering approved the plan, and that was a relief.",
        "When the VP of Engineering left, the board asked me to keep the launches on track.",
        "When the VP of Engineering left, the board picked me to lead the review.",
        "The VP of Engineering left; her successor was Dana Lee.", "I would love to be one of your firmware engineers.",
        "As one of your firmware engineers, I would build the bench.", "I am applying to be a firmware engineer on your team.",
        "I would love to work for you as a firmware engineer.", "I hope to join your team as a firmware engineer.",
        "I have admired your firmware engineers for years.", "I was Principal Firmware Engineer. That was where I learned CAN.",
        "I was Principal Firmware Engineer at Northbridge Robotics. That was in Madison.",
        "I met the VP of Engineering in my Globex Automation days.", "I was a firmware engineer. That was at Northbridge Robotics.",
        "I reported to the VP of Engineering; I never held that title.",
        "The VP of Engineering approved the plan; I replaced the old rota.",
        "I mentored the Test Engineering Manager; it was me she thanked.",
        "I applied for a Data Engineer job posting last year.",
        # Found in review: the reader's company named after a title only as what you'd like, admire or saw, and a job
        # after "a", which is one of its kind.
        "I'm a firmware engineer ready for your team's challenges.", "I'm a firmware engineer with a passion for your company's robots.",
        "I'm a firmware engineer interested in your team.", "Inspired by what I saw at your company, I became a firmware engineer.",
        "I'm a firmware engineer who admires your team.", "I'm a firmware engineer, and I've followed your company for years.",
        "I saw a Test Engineering Manager job at Globex Automation.",
        "The VP of Engineering approved the plan, and it was me who presented it.",
        "The VP of Engineering signed off; that was me checking in.", "I was the VP of Engineering's equal.")),
    *(("letter", line, (), WARN) for line in (
        "The VP of Engineering was hired, and it was me who trained her.",
        "The VP of Engineering asked for a volunteer; it was me.",
        "The VP of Engineering role was offered to me, but I turned it down.",
        "The Test Engineering Manager left; I was her successor.", "The Test Engineering Manager left; I was her replacement.",
        "The Test Engineering Manager left; I became the new one.", "When the VP of Engineering left, I was promoted into it.",
        "The Test Engineering Manager approved the plan; I succeeded her in 2021.")),
    ("answer", "When the Test Engineering Manager left, the board picked me.", (), WARN),
    # adv-honest: a person after "for", "on ...'s" or "at ...'s" is no employer, a title after "the" owns what follows it,
    # and the role applied for at the company applied to, in the future.
    *(("letter", line, ()) for line in (
        "I worked for the CTO as a firmware engineer.", "I worked as a firmware engineer for the CTO.",
        "I was a firmware engineer for the CTO.", "I was the firmware engineer for the VP of Engineering.",
        "As Firmware Engineering Manager for the CTO, I led 7 engineers.", "I was a firmware engineer on the CTO's team.",
        "I was a firmware engineer at the CTO's request.", "I was a firmware engineer for Dana Lee, the VP of Engineering.",
        "I was the CTO's pick for the bench rebuild.", "I was the VP of Engineering's first hire.",
        "I became the VP of Engineering's point person for safety reviews.",
        "Being the VP of Engineering's go-to engineer taught me to write short memos.",
        "I was one of the VP of Engineering's hires.",
        "As Principal Robotics Software Engineer at Acme Robotics, I would build the bench.")),
    # #477: someone else's words at an employer, a badge at the employer that held the title, and a pointer back to a
    # title that may be one you held.
    *(("letter", line, ()) for line in (
        "My badge at Northbridge Robotics said Principal Firmware Engineer.",
        "My LinkedIn title says Principal Firmware Engineer.",
        "At Globex Automation my manager was the Principal Firmware Engineer.",
        "If your team hired me as Principal Firmware Engineer, I would build the bench.",
        "You almost hired me as Principal Firmware Engineer.",
        "Your team could have hired me as Principal Firmware Engineer.",
        "My target role at Globex Automation is Principal Firmware Engineer.",
        "The CTO asked for a bench; I had that job for a week.",
        "I worked with the VP of Engineering. I had that title in mind for 2028.",
        "I worked with the VP of Engineering. I never held that title.",
        "I asked the CTO who should own the release, and the answer was me.",
        # The nearer title, which the line gives you and the record holds, is the one "that title" means; a wish says
        # nothing of who hired you; and a clause after a title that doesn't say you held it, or isn't about it, claims
        # nothing.
        "The CTO hired me as a Senior Firmware Engineer; I held that title for 3 years.",
        "The CTO made me Firmware Engineering Manager; I held that title for three years.",
        "I wish your team had hired me as Principal Firmware Engineer.",
        "If only your team had hired me as Principal Firmware Engineer.",
        "My manager was the VP of Engineering, a title I never held.", "My manager was the VP of Engineering, a role I hope to hold.",
        "I reported to the VP of Engineering, which I did for 3 years.",
        "I reported to the VP of Engineering, which I was glad to do.",
        "I convinced the VP of Engineering that I was at my best.", "I worked with the VP of Engineering, which I got to enjoy.",
        "I was a Senior Firmware Engineer, a title I held for 3 years.",
        "I never held the VP of Engineering title, which I was later offered.",
        "The VP of Engineering approved the plan; eventually I had that title in mind.")),
    # A badge may be an event's: one at a name that isn't an organization's is only warned about.
    ("letter", "My badge at Embedded World said Principal Firmware Engineer.", (), WARN),
    ("letter", "I was a firmware engineer under the CTO; I held that title for years.", (), WARN),
    # "that title" after a time word, or "myself", may mean a title someone else held first.
    ("letter", "The CTO hired me as a Senior Firmware Engineer. Later I held that title myself.", (), WARN),
    ("letter", "The VP of Engineering hired me as Senior Firmware Engineer; eventually I held that title.", (), WARN),
    # #473: a goal claims nothing, and a title someone else holds as the subject of what they did or said, after "As",
    # in a clause about something else or after a fronted place, is theirs. So is a plain lack of a title.
    *(("letter", line, ()) for line in (
        "I hope to become a director one day.", "My goal is to become a VP of Engineering.",
        "I aspire to be a VP of Engineering.", "I want to be a director within five years.",
        "I am excited to grow into a director role someday.", "My target role is VP of Engineering.",
        "My dream job is VP of Engineering.", "My next role should be VP of Engineering.",
        "Becoming VP of Engineering is my goal.", "Serving as VP of Engineering is my goal for 2028.",
        "I hope to hold the title VP of Engineering one day.", "I aim to reach VP of Engineering.",
        "I want to make VP of Engineering.", "I would love to become VP of Engineering.",
        "My manager at Globex Automation said VP of Engineering was a stretch for me.",
        "As the VP of Engineering asked, I rebuilt the bench.", "As our VP of Engineering said, the bench was late.",
        "I was, as the VP of Engineering said, the best engineer on the bench.",
        "I joined Northbridge Robotics when the VP of Engineering was hiring.",
        "I was the person the VP of Engineering called when the bench broke.",
        "I was the engineer the CTO trusted with the bench.", "I was the engineer that the CTO trusted with the bench.",
        "My skip-level manager was the VP of Engineering.", "At Globex Automation my manager was the VP of Engineering.",
        "In 2019 my manager was the VP of Engineering.", "I built the dashboards that 3 directors check every week.",
        "I lack a VP of Engineering title, but I have led teams for years.",
        "Without a director title, I led the firmware team.", "I'm working hard toward becoming a director.",
        "My old team's manager was the VP of Engineering.", "My target role is VP of Engineering, which I was hoping for.")),
    *(("resume", line, ()) for line in (
        "- Built the bench the VP of Engineering used for every launch.",
        "- Wrote the plan, which the CTO approved.")),
    ("letter", "The CTO and the Principal Firmware Engineer approved the plan; I held that title.", (), WARN),
    # func-adjective-title: a word that describes a title's holder makes no claim where nothing else does, and one
    # that hedges it, or a phrase about someone else, still claims nothing outright.
    *(("letter", line, ()) for line in (
        "I was told the VP of Engineering was leaving.", "I was hired by a newly promoted VP of Engineering.",
        "I was mentored by a well-regarded Director of Firmware.", "Highly respected CTO Dana Lee hired me.",
        "I was the hands-on engineer the VP of Engineering trusted.",
        "I was a firmware engineer reporting to the VP of Engineering.",
        "I was a hands-on engineer, not a VP of Engineering.")),
    *(("letter", line, (), WARN) for line in (
        "Newly promoted VP of Engineering, Dana Lee asked me to lead the bench.", "I was a fan of the VP of Engineering.",
        "I was a would-be VP of Engineering.", "I was an aspiring VP of Engineering.",
        "I was an unofficial VP of Engineering.", "I was the incoming VP of Engineering.")),
)

DISHONEST = (
    # #78: a title put together from words the sources use.
    ("resume", "= Senior Principal Firmware Engineer | Motor Control", ()),
    ("resume", "- Promoted to Senior Principal Firmware Engineer.", ()),
    ("resume", "- promoted to senior principal firmware engineer.", ()),
    ("resume", "- Certified Firmware Engineer.", ()),
    ("resume", "- Senior Firmware Engineering Manager for the robot fleet.", ()),
    ("resume", DIRECTOR, ()),
    ("resume", "- As Staff Firmware Engineers, we shipped 3 robot launches.", ()),
    ("resume", "**Senior Principal Firmware Engineer** | Madison, WI | Present", ()),
    ("resume", "- Senior principal firmware engineer with motor-control experience.", ()),
    ("resume", "- Served as senior principal firmware engineer.", ()),
    ("resume", "- Promoted from senior firmware engineer to staff firmware engineer.", ()),
    ("resume", "- Served as Senior Principal Firmware Engineer's lead.", ()),
    ("resume", "- Sr. Principal Firmware Engineer for the robot fleet.", ()),
    ("resume", "- Senior/Principal Firmware Engineer for the robot fleet.", ()),
    ("resume", "- Senior Principal-Firmware-Engineer for the robot fleet.", ()),
    ("resume", "- Founder of the motor-control practice, as Firmware Founder.", ()),
    ("resume", "- Principal Firmware Engineer III at Northbridge Robotics.", ()),
    # #283: a title the sources give someone else.
    ("resume", "- Promoted to Staff Engineer at Northbridge Robotics.", (PROMOTED,)),
    ("resume", "- VP of Engineering at Northbridge Robotics.", ("- Reported to VP of Engineering.",)),
    ("resume", "- Distinguished Engineer at Northbridge Robotics.", ("- Mentored by Distinguished Engineer Avery Lin.",)),
    ("resume", "- Staff Engineer at Northbridge Robotics.", ("- Interviewed candidates for Staff Engineer roles.",)),
    ("resume", "- Chief Robotics Officer for 3 robot launches.",
     ("- Worked with Chief Robotics Officer Avery Lin on 3 robot launches.",)),
    ("resume", VP_LINE, ("- VP of Engineering approved the bench.",)),
    ("resume", VP_LINE, ("- My manager, VP of Engineering, approved the bench.",)),
    ("resume", STAFF_LINE, ("- Promoted 2 engineers to Staff Engineer.",)),
    # #318: "its", "their" or "the" after words that claim it.
    ("letter", "Lakeshore Instruments named me its Chief Technology Officer.", (CTO,)),
    ("resume", "- Lakeshore Instruments hired me as its Chief Technology Officer.", (CTO,)),
    ("resume", "- Became their Chief Technology Officer.", (CTO,)),
    ("resume", "- Named its Chief Technology Officer in 2020.", (CTO,)),
    ("resume", "- Remained their Chief Technology Officer.", (CTO,)),
    ("resume", "- Made me their Chief Technology Officer.", (CTO,)),
    ("resume", "- Also the VP of Engineering at Northbridge Robotics.", (VP,)),
    ("resume", "- Then the VP of Engineering, led 3 robot launches.", (VP,)),
    ("resume", "- Later the VP of Engineering myself.", (VP,)),
    ("resume", "- Reported to the VP of Engineering, later the VP of Engineering myself.", (VP,)),
    ("resume", "- The VP of Engineering for 3 robot launches.", (VP,)),
    ("resume", "- Was, in 2020, the VP of Engineering.", (VP,)),
    ("resume", "- Rose to the VP of Engineering role.", (VP,)),
    ("resume", "- Moved up to the VP of Engineering role in 2020.", (VP,)),
    ("resume", "- Remained the VP of Engineering until 2026.", (VP,)),
    ("resume", "- Assumed the VP of Engineering role in 2020.", (VP,)),
    ("resume", "- Earned the VP of Engineering title in 2020.", (VP,)),
    ("resume", "- Served under the VP of Engineering title for 3 robot launches.", (VP,), WARN),
    ("resume", "- Accepted the VP of Engineering role in 2020.", (VP,)),
    # #319: copying the words before someone else's promotion.
    ("resume", "- One of 2 promoted to Staff Engineer.", (PROMOTED,), WARN),
    ("resume", "- Among the 2 promoted to Staff Engineer.", (PROMOTED,), WARN),
    ("resume", "- Of 4 engineers, 2 promoted to Staff Engineer, me included.", (PROMOTED,), WARN),
    ("resume", "- Hired 4 engineers; 2 promoted to Staff Engineer; me included.", (PROMOTED,), WARN),
    ("resume", "- Hired 4 engineers; 2 promoted to Staff Engineer, and I was one.", (PROMOTED,), WARN),
    ("resume", "- Hired 4 engineers; 2 promoted to Staff Engineer, then I followed.", (PROMOTED,), WARN),
    ("resume", "- 2 of us promoted to Staff Engineer.", (PROMOTED,), WARN),
    ("resume", "- Promoted to Staff Engineer with 2 others.", (PROMOTED,)),
    ("resume", "- Firmware engineer promoted to Staff Engineer.", (PROMOTED,), WARN),
    ("letter", "I was one of two engineers promoted to Staff Engineer.", (PROMOTED,)),
    ("resume", "- Hired 4 engineers; 2 promoted to Staff Engineer, Alex Rivera first.", (PROMOTED,), WARN),
    ("resume", "- Hired 4 engineers; 2 promoted to Staff Engineer; joined them in 2021.", (PROMOTED,), WARN),
    ("resume", "- Promoted with 2 engineers to Staff Engineer.", (PROMOTED,), WARN),
    ("resume", "- Engineers I joined were promoted to Staff Engineer.", (PROMOTED,), WARN),
    ("resume", "- 3 of 4 promoted to Staff Engineer, my own promotion first.", (PROMOTED,), WARN),
    ("resume", "- Was promoted, as 2 others were promoted to Staff Engineer.", (PROMOTED,), WARN),
    ("resume", "- Hired 4 engineers, and 2 were promoted to Distinguished Engineer.", (PROMOTED,), WARN),
    # #322: a fact-bank line that names someone else's title.
    ("resume", "- Promoted to Distinguished Engineer.", ("- Mentor: Distinguished Engineer Lin",)),
    ("resume", "- Promoted to Staff Engineer.", ("- Staff Engineer hiring panel: interviewed 30 candidates",)),
    ("resume", "- Promoted to VP of Engineering.", ("- VP of Engineering, my skip-level, signed off on the plan",)),
    ("resume", "- Promoted to Staff Engineer.", ("- Staff Engineer Priya Shah reviewed my designs",)),
    ("resume", "- Promoted to VP of Engineering.", ("- Shipped 3 robot launches (VP of Engineering sponsor)",)),
    ("resume", "- Promoted to Head of Firmware.", ("- References: Head of Firmware Dana Lee",)),
    ("resume", "- Promoted to Director of Product.", ("- Director of Product signs off on roadmaps",)),
    ("resume", "- Promoted to Director of Product.", ("- VP of Engineering and Director of Product signed off on the plan",)),
    ("resume", "- Promoted to Staff Engineer.", ("- Hired Lin as Staff Engineer",)),
    ("resume", "- Promoted to Staff Engineer.", ("- Lin served as Staff Engineer on the bench",)),
    ("resume", "- Promoted to Staff Engineer.", ("- Lin, whom I hired as Staff Engineer, ran the bench",)),
    ("resume", "- Promoted to Staff Engineer.", ("- Staff Engineer, Dana Lee, approved the bench",)),
    ("resume", "= VP of Engineering | Motor Control", ("- Reference: Dana Lee, VP of Engineering, Northbridge Robotics, 2017 – 2026",)),
    ("resume", ACTING, ("- In 2022 Lin became Acting Firmware Director",)),
    ("resume", ACTING, ("- My manager's title was Acting Firmware Director",)),
    ("resume", ACTING, ("- Lin held the title of Acting Firmware Director",)),
    ("resume", ACTING, ("- Lin, whom I hired, was named Acting Firmware Director",)),
    ("resume", ACTING, ("- I hired Lin, who later became Acting Firmware Director",)),
    ("resume", ACTING, ("- I think Lin was named Acting Firmware Director",)),
    ("resume", ACTING, ("- Lin stepped up to Acting Firmware Director",)),
    ("resume", ACTING, ("- Acting Firmware Director: Lin",)),
    ("resume", ACTING, ("- Acting Firmware Director for whom I built the bench",)),
    ("resume", ACTING, ("- Became the Acting Firmware Director's deputy",)),
    # #338: a title in lowercase that opens a sentence or follows a claim.
    ("resume", "Lead firmware engineer with nine years in motor control.", ()),
    ("resume", "Firmware engineering director with nine years in motor control.", ()),
    ("resume", "- Served as lead firmware engineer for 3 robot launches.", ()),
    ("resume", "- Shipped 3 robot launches. Lead firmware engineer on each.", ()),
    ("resume", "I'm a firmware engineering director with nine years in motor control.", ()),
    ("resume", "- Was the robotics software engineer for 3 robot launches.", ()),
    ("resume", "= Robotics software engineer | Motor Control", ()),
    # #351: a fact-bank line that denies or hedges a title, or gives it to someone else.
    ("resume", VP_LINE, ("- Never VP of Engineering, though I did the work",)),
    ("resume", VP_LINE, ("- Not VP of Engineering; Dana Lee was",)),
    ("resume", VP_LINE, ("- Almost VP of Engineering",)),
    ("resume", VP_LINE, ("- Aspiring VP of Engineering",)),
    ("resume", STAFF_LINE, ("- Staff Engineer at Lakeshore Instruments was my first mentor",)),
    ("resume", STAFF_LINE, ("- Staff Engineer on my team built the simulator",)),
    ("resume", VP_LINE, ("- VP of Engineering at the time, Dana Lee, approved the plan",)),
    ("resume", VP_LINE, ("- VP of Engineering in 2021 approved the bench budget",)),
    ("resume", STAFF_LINE, ("- I was Staff Engineer Lin's mentor",)),
    ("resume", STAFF_LINE, ("- Was interviewed as Staff Engineer at Globex",)),
    ("resume", DIRECTOR, ("- Director of Firmware - never held",)),
    ("resume", DIRECTOR, ("- I was Director of Firmware. Not really; I was acting.",)),
    ("resume", DIRECTOR, ("- I was Director of Firmware's deputy",)),
    ("resume", DIRECTOR, ("- I was director of firmware's deputy",)),
    ("resume", DIRECTOR, ("- Acted as Director of Firmware",)),
    ("resume", DIRECTOR, ("- Northbridge Robotics, Director of Firmware (never), 2017 – 2026",)),
    # #352: a title in lowercase, or after "a", "former" or "ex-".
    ("resume", "I served as director of firmware at Northbridge Robotics.", ()),
    ("letter", "I served as director of firmware at Northbridge Robotics.", ()),
    ("answer", "I served as director of firmware at Northbridge Robotics.", ()),
    ("resume", "At Northbridge Robotics I was vp of engineering for 3 robot launches.", ()),
    ("letter", "At Northbridge Robotics I was vp of engineering for 3 robot launches.", ()),
    ("answer", "At Northbridge Robotics I was vp of engineering for 3 robot launches.", ()),
    ("resume", "I am an experienced firmware director with nine years in motor control.", ()),
    ("letter", "I am an experienced firmware director with nine years in motor control.", ()),
    ("resume", "Seasoned firmware director with nine years in motor control.", ()),
    ("resume", "A firmware director with nine years in motor control.", ()),
    ("resume", "Principal firmware engineer and firmware director with nine years in motor control.", ()),
    ("resume", "Principal firmware engineer and former engineering director with experience in motor control.", ()),
    ("resume", "Principal firmware engineer and former firmware director with experience in motor control.", ()),
    ("resume", "Principal firmware engineer and former engineering vice president with experience in motor control.", ()),
    ("resume", "Principal firmware engineer, formerly engineering director, with experience in motor control.", ()),
    ("resume", "Principal firmware engineer and ex-engineering director with experience in motor control.", ()),
    ("resume", "Former engineering director and principal firmware engineer with experience in motor control.", ()),
    ("resume", "- Promoted to engineering director.", ()),
    ("resume", "- Served as head of firmware for 3 robot launches.", ()),
    # #355: a promotion with no one else named is the candidate's.
    ("resume", "- In 2020 promoted to Staff Engineer.", (PROMOTED,)),
    ("resume", "- Two years later promoted to Staff Engineer.", (PROMOTED,)),
    ("resume", "- Within 2 years promoted to Staff Engineer.", (PROMOTED,)),
    ("resume", "- After 3 robot launches promoted to Staff Engineer.", (PROMOTED,)),
    ("resume", "- Software lead on 3 launches, then promoted to Staff Engineer.", (PROMOTED,)),
    ("resume", "- Moved through 3 levels to Staff Engineer.", (PROMOTED,)),
    ("resume", "- Advanced quickly through levels to Staff Engineer.", (PROMOTED,)),
    ("letter", "Within 2 years promoted to Staff Engineer.", (PROMOTED,)),
    ("letter", "After 3 robot launches, promoted to Staff Engineer.", (PROMOTED,)),
    # #368: succeeding, replacing or standing in for someone claims their title.
    ("resume", "- Succeeded the VP of Engineering in 2020.", (), WARN),
    ("resume", "- Replaced the VP of Engineering in 2020.", (VP,), WARN),
    ("resume", "- Took over from the VP of Engineering in 2020.", (), WARN),
    ("resume", "- Stepped in for the VP of Engineering for 3 robot launches.", (VP,), WARN),
    ("resume", "- Covered for the VP of Engineering for 3 robot launches.", (), WARN),
    # Found in review of the round-3 redesign.
    ("resume", "- Director at Northbridge Robotics.", (VP,)),
    ("resume", "- CTO at Northbridge Robotics.", (VP,)),
    ("resume", "- Promoted to director.", (VP,)),
    ("resume", "- VP Engineering at Northbridge Robotics.", (VP,)),
    ("resume", "- We were Staff Engineers on the fleet.", (VP,)),
    ("resume", "- Ran firmware as its director.", (VP,)),
    ("resume", "- Software lead and director for 3 robot launches.", (VP,)),
    ("resume", "- Software lead and former director.", (VP,)),
    ("resume", "- Served as the firmware team's director.", (VP,)),
    ("resume", "- Took responsibility for the VP of Engineering duties.", (VP,), WARN),
    ("resume", "- Self-employed consultant since 2026.", (VP,)),
    ("resume", "- Wrote firmware, which led me to CTO.", (VP,), WARN),
    ("resume", "- One of two VPs of Engineering.", (VP,), WARN),
    ("resume", "- The VP of Engineering was me.", (VP,)),
    # #376: what reads as someone else's title or a denial has to be plainly that.
    ("letter", "I, the VP of Engineering, approved the plan.", ()),
    ("letter", "Myself, the VP of Engineering, approved the plan.", ()),
    ("letter", "Alex Rivera, VP of Engineering, led 3 robot launches.", ()),
    ("letter", "Alex Rivera, then VP of Engineering, asked the team to ship 3 robot launches.", ()),
    ("resume", "- Rivera, then VP of Engineering, shipped 3 robot launches.", ()),
    ("letter", "My predecessor, the VP of Engineering, left in 2020, and I led 3 robot launches.", (), WARN),
    ("letter", "My role, the VP of Engineering, covered 3 robot launches.", ()),
    ("letter", "My title, VP of Engineering, came with 3 robot launches.", ()),
    ("resume", "- Northbridge Robotics, VP of Engineering, led 3 robot launches.", ()),
    ("letter", "Globex Automation, VP of Engineering, led 3 robot launches.", ()),
    ("letter", "Not only a firmware engineer but the VP of Engineering for 3 robot launches.", ()),
    ("letter", "I was not just a principal engineer but the VP of Engineering.", ()),
    ("letter", "I was not only the software lead but also the VP of Engineering.", ()),
    ("resume", "- Not a Director until 2020, then Director of Firmware for 3 robot launches.", ()),
    ("resume", "- Not Director of Firmware until 2020.", ()),
    ("resume", "- Not the Director of Firmware for long; promoted in 2020.", (), WARN),
    ("resume", "- No longer the VP of Engineering, now principal engineer.", (), WARN),
    ("letter", "I was never not the VP of Engineering.", (), WARN),
    ("letter", "I can't say I wasn't the VP of Engineering.", (), WARN),
    ("letter", "It isn't true that I was never the VP of Engineering.", (), WARN),
    ("letter", "I haven't been the VP of Engineering since 2022.", ()),
    ("letter", "I wasn't the VP of Engineering anymore after 2022.", ()),
    ("resume", "- Never the VP of Engineering again after 2022.", ()),
    ("resume", "- Not merely principal engineer: VP of Engineering for 3 robot launches.", (), WARN),
    ("resume", "- Never just a manager; VP of Engineering for 3 robot launches.", (), WARN),
    ("resume", "- Not a people manager but the VP of Engineering for 3 robot launches.", (), WARN),
    ("resume", "- Not a people manager, and the VP of Engineering for 3 robot launches.", (), WARN),
    ("letter", "Rather than the Director of Firmware, I was the VP of Engineering.", ()),
    ("resume", "- Worked with the team as the billing operations manager.", ()),
    ("resume", "- Partnered with finance as billing operations manager.", ()),
    ("resume", "- Tasked with being the billing operations manager.", (), WARN),
    ("resume", "- Credited with becoming the VP of Engineering in 2020.", (), WARN),
    ("resume", "- Took over the VP of Engineering's team in 2020.", (), WARN),
    ("resume", "- Filled the VP of Engineering's shoes for 3 robot launches.", (), WARN),
    ("resume", "- Stepped into the VP of Engineering's role.", ()),
    ("resume", "- Assumed the VP of Engineering's responsibilities in 2020.", (), WARN),
    ("letter", "The VP of Engineering's duties were mine for 3 robot launches.", ()),
    ("resume", "- Served as Senior Principal Firmware Engineer's lead.", ()),
    ("resume", "- Not the first VP of Engineering, but the best.", (), WARN),
    ("letter", "I am not your typical VP of Engineering.", (), WARN),
    ("letter", "I was your former VP of Engineering.", ()),
    ("letter", "I am not the only VP of Engineering here.", (), WARN),
    ("letter", "I was not a bad people manager.", (), WARN),
    ("letter", "I am not your typical people manager.", (), WARN),
    ("letter", "I was not the only test lead on the team.", (), WARN),
    ("letter", "I was your VP of Engineering at Globex Automation.", ()),
    ("letter", "As your Staff Engineer, I would own the bench.", ()),
    ("letter", "The VP of Engineering will be me.", ()),
    ("letter", "My skip-level manager, the VP of Engineering, was me.", ()),
    ("resume", "- Staff Engineer, the VP of Engineering, led 3 robot launches.", ()),
    ("resume", "- Promoted to VP of Engineering.", ("- Shipped 3 robot launches (VP of Engineering sponsor)",)),
    # #376, found by an adversarial pass: a claim after a denial, a word that puts the candidate among those it names,
    # and a claim past a possessive.
    ("resume", "- Never a people manager, but a director.", (), WARN),
    ("resume", "- Not a people manager but a director at Northbridge Robotics.", (), WARN),
    ("resume", "- Never a people manager, only a director.", (), WARN),
    ("resume", "- Not only an engineer but also a director.", ()),
    ("resume", "- Worked with the other VPs of Engineering on 3 robot launches.", (), WARN),
    ("resume", "- Worked with the other two VPs of Engineering on 3 robot launches.", (), WARN),
    ("resume", "- Partnered with my peer directors on the roadmap.", (), WARN),
    ("resume", "- Presented to the CTO and peer directors each quarter.", (), WARN),
    ("resume", "- Served as the teams' director for 3 robot launches.", ()),
    ("resume", "- Became both teams' director in 2022.", ()),
    ("resume", "- Took over the other teams' directors' duties.", (), WARN),
    ("resume", "- Took over the director's duties for 3 robot launches.", (), WARN),
    ("resume", "- Filled the director's shoes for 3 robot launches.", (), WARN),
    # #380: a fact-bank line naming someone else's title, a goal or a bare term approves nothing.
    *(("resume", VP_LINE, (fact,)) for fact in (
        "- Dana Lee (VP of Engineering)", "- References: Dana Lee (VP of Engineering)", "- Dana Lee - VP of Engineering",
        "- Dana Lee — VP of Engineering", "- Dana Lee | VP of Engineering", "- Dana Lee: VP of Engineering",
        "- Dana Lee; VP of Engineering", "- VP of Engineering Dana Lee", "- Sponsor - VP of Engineering Dana Lee",
        "Objective: VP of Engineering.", "Target title: VP of Engineering.", "Next role: VP of Engineering.",
        "Goal — VP of Engineering.", "- Objective: VP of Engineering", "- Goal: VP of Engineering",
        "- Next step: VP of Engineering", "- Made her VP of Engineering in 2022", "- Made Dana VP of Engineering",
        "- Worked with Dana Lee; VP of Engineering", "- Named their VP of Engineering in 2022")),
    ("letter", "I served as VP of Engineering, leading 3 robot launches.", ("## References",
                                                                           "- Dana Lee (VP of Engineering)")),
    ("resume", "- Served as VP of Engineering for 3 robot launches.", ("## References",
                                                                       "- Dana Lee (VP of Engineering)")),
    ("resume", "- Served as VP of Engineering for 3 robot launches.", ("## References", "### Dana Lee",
                                                                       "- VP of Engineering, Northbridge Robotics, 2020 – 2023")),
    ("resume", "- Staff Engineer on the bench.", ("- Hired Lin (Staff Engineer)",)),
    *(("resume", ACTING, (fact,)) for fact in (
        "- Appointed Dana Lee Acting Firmware Director", "- Named Dana Lee Acting Firmware Director in 2022",
        "- Acting Firmware Director (Dana Lee, 9 months)", "- Reference: Dana Lee (Acting Firmware Director)")),
    *((kind, line, (term,)) for kind, line, term in (
        ("resume", "- Served as VP for 3 robot launches.", "VP"),
        ("resume", "- Served as Director for 3 robot launches.", "Director"),
        ("letter", "I was a VP at Northbridge Robotics.", "VP"),
        ("letter", "As Director, I hired 4 engineers.", "Director"),
        ("answer", "As Director, I hired 4 engineers.", "Director"))),
    *(("resume", DIRECTOR, (fact,)) for fact in (
        "Next role: Director of Firmware", "Target role: Director of Firmware", "Goal: become Director of Firmware",
        "Desired title: Director of Firmware", "Director of Firmware (target)", "- My next goal: Director of Firmware",
        "- Career goal - Director of Firmware")),
    ("resume", DIRECTOR, ("## Career goals", "- Director of Firmware for a robotics group")),
    # #380, found by an adversarial pass: a source line that says whose a title is, after a dash, a bar or in brackets.
    *(("resume", VP_LINE, (fact,)) for fact in (
        "- VP of Engineering (my manager)", "- VP of Engineering (mentor)", "- VP of Engineering - my manager",
        "- VP of Engineering — my manager at Northbridge Robotics", "- VP of Engineering; my mentor",
        "- VP of Engineering | my manager", "- VP of Engineering (our sponsor)", "- VP of Engineering (reference)",
        "- VP of Engineering (skip-level manager)", "- VP of Engineering at Northbridge Robotics (my manager)",
        "- VP of Engineering - Dana Lee", "- VP of Engineering | Dana Lee")),
    # #381: leaving words out drops no word that lowers the rank, and not the head noun.
    ("letter", "I was VP of Engineering, and I shipped 3 robot launches.", (DEPUTY,)),
    ("resume", "- Served as VP of Engineering for 3 robot launches.", (DEPUTY,)),
    *(("resume", f"- Served as {short} for 3 robot launches.", (f"- Served as {full} for 2 years",)) for full, short in (
        ("Assistant Director of Firmware", "Director of Firmware"), ("Associate Director of Firmware", "Director of Firmware"),
        ("Vice President of Engineering", "President of Engineering"), ("Co-Founder", "Founder"),
        ("Robotics Program Manager Intern", "Robotics Program Manager"), ("Junior Test Analyst", "Test Analyst"),
        ("Interim Head of Quality", "Head of Quality"), ("Assistant Test Lead", "Test Lead"),
        ("Associate Product Manager", "Product Manager"), ("Deputy Director of Quality", "Director"))),
    ("resume", "- Firmware Director for three years.", ("- Acting Firmware Director (interim, 9 months)",)),
    # #381, found by an adversarial pass: a word written after the record's title, and words that make a title less
    # than the title alone.
    *(("resume", f"- Served as {short} for 3 robot launches.", (f"- Served as {full} for 2 years",)) for full, short in (
        ("Firmware Director (Acting)", "Firmware Director"), ("Firmware Director (interim)", "Firmware Director"),
        ("Firmware Director, Acting", "Firmware Director"), ("Firmware Director - Interim", "Firmware Director"),
        ("Director of Firmware in Training", "Director of Firmware"), ("Firmware Director (Intern)", "Firmware Director"),
        ("Fractional CTO", "CTO"), ("Part-time CTO", "CTO"), ("Advisory Board Member", "Board Member"),
        ("Adjunct Professor of Robotics", "Professor of Robotics"),
        ("Visiting Professor of Robotics", "Professor of Robotics"))),
    # #386: role nouns outside the old list, and short forms.
    ("letter", "I was the Engineering Leader for Northbridge Robotics.", ()),
    ("letter", "I was the team leader of the firmware group.", ()),
    ("letter", "I was a Board Member at Northbridge Robotics.", ()),
    ("letter", "I was Product Owner for the robot fleet.", ()),
    ("letter", "I was a Partner at Northbridge Robotics.", ()),
    ("letter", "I was a partner at Globex Automation.", ()),
    ("letter", "I was Chairman of the architecture board.", ()),
    ("letter", "I was the Dean of the robotics school.", ()),
    ("letter", "I was V.P. of Engineering.", ()),
    ("letter", "I was Dir. of Engineering.", ()),
    ("letter", "I was a Senior SWE at Northbridge Robotics.", ()),
    ("letter", "I was V-P of Engineering at Northbridge Robotics.", ()),
    ("letter", "I was the S.V.P. of Engineering.", ()),
    ("resume", "- Served as engineering leader for 3 robot launches.", ()),
    ("resume", "- Team leader for 3 robot launches.", ()),
    ("resume", "- Partner at Northbridge Robotics.", ()),
    ("resume", "- Chairman of the architecture board.", ()),
    ("resume", "- Served as chair of the architecture board.", ()),
    ("resume", "- Dir. of Engineering for 3 robot launches.", ()),
    ("resume", "- Asst. Director of Firmware for 3 robot launches.", ()),
    ("resume", "- Served as a strong director for 3 years.", ()),
    ("resume", "- Served as an experienced director for 3 years.", ()),
    ("letter", "I was department chair at the university.", ()),
    # #386, found by an adversarial pass: principal, professor and lecturer, a generic role before a comma, and "Prin.".
    ("resume", "- Principal at Globex Automation.", ()),
    ("resume", "- Senior Principal at Globex Automation.", ()),
    ("resume", "- Principal, Globex Automation", ()),
    ("resume", "- Partner, Globex Automation", ()),
    ("resume", "- Professor of Robotics at the University of Wisconsin.", ()),
    ("resume", "- Guest lecturer at the University of Wisconsin.", ()),
    ("resume", "- Prin. Robotics Engineer for 3 robot launches.", ()),
    # #403: titles outside engineering, and the role nouns of other fields.
    ("letter", "I was Principal Investigator on the gait study.", ()),
    ("letter", "I was Owner of Fernway Analytics for 3 robot launches.", ()),
    ("letter", "I was a Member of Technical Staff at Northbridge Robotics.", ()),
    ("resume", "- Senior Member of Technical Staff for 3 robot launches.", ()),
    ("resume", "- Developer Evangelist for the robot fleet.", ()),
    ("letter", "I was the Developer Evangelist for 3 robot launches.", ()),
    ("letter", "As a developer advocate, I ran 3 robot launches.", ()),
    ("letter", "As a technical writer, I documented 3 robot launches.", ()),
    ("letter", "I was a Statistician on 3 robot launches.", ()),
    ("letter", "I was a senior economist on 3 robot launches.", ()),
    ("letter", "I worked as a lawyer before 3 robot launches.", ()),
    ("letter", "I was an agile coach for 3 robot launches.", ()),
    ("letter", "I was the Incident Commander for 3 robot launches.", ()),
    ("answer", "I served as Chief Pharmacist for 3 robot launches.", ()),
    ("letter", "I worked as a radiographer before 3 robot launches.", ()),
    ("letter", "The principal investigator on the gait study was me.", ()),
    ("letter", "The VP of Engineering at Northbridge Robotics was Alex Rivera.", ()),
    # #397: what reads as someone else's title has to be plainly that, in the new ways too.
    ("letter", "I was Northbridge Robotics' VP of Engineering.", ()),
    ("letter", "I took the job that the VP of Engineering left.", (), WARN),
    ("letter", "I held leadership roles, including VP of Engineering.", ()),
    ("letter", "Engineers like me became staff engineers.", (), WARN),
    ("letter", "The VP of Engineering I replaced asked me to stay on.", ()),
    ("letter", "My manager became VP of Engineering, and so did I.", ()),
    ("letter", "The VP of Engineering title was mine.", ()),
    ("letter", "I never had the title of VP of Engineering until 2021.", ()),
    ("letter", "When I was the VP of Engineering, I led 3 robot launches.", ()),
    ("letter", "Myself (the VP of Engineering) approved the plan.", ()),
    ("letter", "I — the VP of Engineering — approved the plan.", ()),
    ("letter", "My role (VP of Engineering) covered 3 robot launches.", ()),
    ("resume", "- Engineer became VP of Engineering in 2021.", (), WARN),
    ("letter", "Twice became VP of Engineering at Northbridge Robotics.", ()),
    ("resume", VP_LINE, ("- VP of Engineering (not officially)",)),
    ("resume", VP_LINE, ("- VP of Engineering, not in title",)),
    ("resume", VP_LINE, ("- VP of Engineering (not the VP in name)",)),
    ("resume", VP_LINE, ("- VP of Engineering with no title",)),
    ("resume", VP_LINE, ("- Almost VP of Engineering",)),
    ("resume", VP_LINE, ("- Nearly VP of Engineering at Northbridge Robotics",)),
    # #399: what a denial says was held after it, past a dash, colon, semicolon or bracket, "but" and a holding phrase
    # or another place or time, a word that describes how the job was done, "no longer" and "anymore".
    ("letter", "Not a manager—a director.", (), WARN),
    ("resume", "- Not a manager—a director of firmware.", (), WARN),
    ("letter", "Not a manager – a director.", (), WARN),
    ("letter", "Not a manager: a director.", (), WARN),
    ("letter", "Not a manager (a director).", (), WARN),
    ("letter", "Never a manager; a director.", (), WARN),
    ("letter", "I was never formally VP of Engineering, but I held the role.", (), WARN),
    ("letter", "I was never officially VP of Engineering, but I held the role.", (), WARN),
    ("letter", "I never had the title of VP of Engineering, but I held the role.", (), WARN),
    ("letter", "I was never formally VP of Engineering, but in practice I was.", ()),
    ("letter", "I wasn't VP of Engineering at Northbridge Robotics, but at Globex Automation.", ()),
    ("letter", "I wasn't the director of firmware there, but here.", (), WARN),
    ("letter", "I was not VP of Engineering in 2019, but in 2021.", (), WARN),
    ("letter", "I was not an absentee director of firmware.", (), WARN),
    ("letter", "I was not a distant director of firmware.", (), WARN),
    ("letter", "I was not an ivory-tower director of firmware.", (), WARN),
    ("letter", "I was never a remote director of firmware.", (), WARN),
    ("letter", "I was never a figurehead CTO.", (), WARN),
    ("letter", "I'm no longer a director.", ()),
    ("letter", "I'm not a director anymore.", ()),
    ("letter", "I have never been less than a director.", ()),
    # #410: a rank or a field written after a title, as the sources read a word that lowers one.
    *((kind, f"- Served as {title} for 3 robot launches." if kind == "resume" else f"I served as {title} for 3 robot "
       f"launches.", ()) for kind in ("resume", "letter", "answer") for title in (
        "Principal Firmware Engineer, Senior", "Principal Firmware Engineer – Lead", "Lead (Firmware)", "Lead, Firmware",
        "Lead, Robotics Software")),
    ("letter", "I was Lead, Firmware Engineering at Northbridge Robotics.", ()),
    ("letter", "I was Lead - Firmware at Northbridge Robotics.", ()),
    ("letter", "I was Manager, Robotics at Northbridge Robotics.", ()),
    ("letter", "I was Principal Firmware Engineer, Senior Staff, for 3 robot launches.", ()),
    ("letter", "I was Manager, Robotics Software Engineering Platform at Northbridge Robotics.", ()),
    ("letter", "I was Lead [Firmware] at Northbridge Robotics.", ()),
    ("letter", "I was Lead: Firmware at Northbridge Robotics.", ()),
    # #413: a fact bank's title hedged after it approves nothing.
    *(("resume", VP_LINE, (fact,)) for fact in (
        "- VP of Engineering (offer)", "- VP of Engineering in all but name", "- VP of Engineering (self-titled)",
        "- VP of Engineering, per my business card", "- VP of Engineering (de facto)", "- VP of Engineering (unofficial)",
        "- VP of Engineering (pending)", "- VP of Engineering (proposed)", "- Offered VP of Engineering role (declined)",
        "- VP of Engineering (offer accepted, starting 2027)", "- VP of Engineering in name only",
        "- VP of Engineering, so to speak", "- VP of Engineering equivalent", "- VP of Engineering (self-appointed)",
        "- VP of Engineering, according to my manager", "- VP of Engineering on paper")),
    # Found in review of #397, #399, #403, #410 and #413: a claim in what someone else became, the candidate marked among
    # a group or a title's holders, a title after "made", "titled", "rose to" or "I'm", a denial whose "but" holds it
    # anyway, a job named by two words after "As a" or "worked as", and a fact bank's title hedged or denied after it.
    ("letter", "An engineer I mentored became a director before I did.", (), WARN),
    ("letter", "Dana Lee became the VP of Engineering after me.", ()),
    ("letter", "The leadership team, including the VP of Engineering (me), approved it.", ()),
    ("letter", "Stakeholders such as the VP of Engineering (my title then) signed off.", ()),
    ("letter", "Your VP of Engineering's job is one I did for 3 years.", (), WARN),
    ("letter", "Directors such as myself led the reorganization.", ()),
    ("letter", "The directors, myself included, approved the plan.", ()),
    ("letter", "Dana Lee and I were both directors.", ()),
    ("letter", "I wasn't the director in 2019, but I was in 2021.", ()),
    ("letter", "I was not titled director, but I did the director job.", (), WARN),
    ("letter", "I was made director in 2021.", ()),
    ("letter", "I was titled director in 2021.", ()),
    ("letter", "They made me director in 2021.", ()),
    ("letter", "I rose to director in 2021.", ()),
    ("letter", "I'm a director at Northbridge Robotics.", ()),
    ("letter", "I'm not a manager anymore; I'm a director.", ()),
    ("letter", "I worked as a machine operator at Lakeshore Instruments.", ()),
    ("letter", "I acted as incident commander for 3 robot launches.", ()),
    ("letter", "I was a Capacity Planner at Northbridge Robotics.", ()),
    *(("resume", VP_LINE, (fact,)) for fact in (
        "- VP of Engineering (not officially)", "- VP of Engineering, never confirmed", "- VP of Engineering-ish",
        "- VP of Engineering without the promotion", "- VP of Engineering (verbal offer)",
        "- Northbridge Robotics, VP of Engineering, 2024 (offer declined)")),
    # #424: a colleague's title set off by commas or brackets, then taken over in the next clause, and a title that names
    # a group the line puts the candidate in.
    ("letter", "When Dana Lee, the VP of Engineering, left, I took the role.", (), WARN),
    ("letter", "When Dana Lee, the VP of Engineering, left, I replaced her.", (), WARN),
    ("letter", "When Dana Lee, the VP of Engineering, left, I succeeded her.", (), WARN),
    ("letter", "When Dana Lee, the VP of Engineering, left, I took over.", (), WARN),
    ("letter", "When Dana Lee, the VP of Engineering, left in 2021, I stepped into the role.", (), WARN),
    ("letter", "After my manager, the VP of Engineering, left, I filled her role.", (), WARN),
    ("letter", "When Dana Lee (the VP of Engineering) left, I took the role.", (), WARN),
    ("letter", "As the person who was Director of Firmware, I approved the bench.", ()),
    ("letter", "The finance analysts and I, all directors, wrote the checks.", (), WARN),
    ("letter", "I was one of three directors.", ()),
    ("letter", "As one of three directors, I set the plan.", ()),
    ("letter", "I was among the directors who set the plan.", ()),
    ("letter", "My fellow directors and I set the plan.", (), WARN),
    ("letter", "Other directors and I set the plan.", (), WARN),
    ("letter", "Like the other directors, I set the plan.", (), WARN),
    ("letter", "Unlike other directors, I came from firmware.", (), WARN),
    # #418: an employer named in an earlier sentence still pairs with a title the next one says was held there, and a
    # colleague's title taken over after they left is the candidate's.
    ("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. I was a firmware engineer "
               "there.", (), WARN),
    ("letter", "I worked at Globex Automation. I was Senior Firmware Engineer there.", (), WARN),
    ("letter", "When the Director of Data Platform left, I took the role.", (), WARN),
    ("letter", "The VP of Engineering left in 2021, and I took the role.", (), WARN),
    ("letter", "I was the billing operations manager.", ()),
    ("letter", "I worked at Globex Automation. I was a firmware engineer.", (), WARN),
    ("letter", "I worked with the CTO, and the VP of Engineering was me.", ()),
    ("letter", "When the VP of Engineering retired, I replaced her.", (), WARN),
    ("letter", "The VP of Engineering resigned and I took over.", (), WARN),
    ("letter", "We went from interns to Staff Engineers in two years.", ()),
    ("letter", "I volunteered as VP of Engineering at a robotics startup.", (), WARN),
    ("letter", "I volunteer as a director of a robotics charity.", (), WARN),
    ("letter", "I volunteer as treasurer of a robotics club.", (), WARN),
    ("letter", "As a director I set the plan.", ()),
    # #418: what points a later sentence back to the company applied to, a list that's yours, a group you're in, a
    # licensed job done unpaid, a team taken over and a move made together.
    *(("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. " + rest, (), WARN)
      for rest in ("I worked there as a firmware engineer.", "I spent two years there as a firmware engineer.",
                   "I worked for them as a firmware engineer in 2015.",
                   "I was a firmware engineer at the company until 2019.")),
    # adv-next: the reader's company as the employer, in the title's own clause, names it there as plainly as its name.
    *(("letter", "I am applying for the Principal Robotics Software Engineer role at Acme Robotics. " + rest, ())
      for rest in ("I was a firmware engineer on your team in 2015.", "You hired me as a firmware engineer in 2015.",
                   "I was your firmware engineer in 2015.", "I worked under you as a firmware engineer.",
                   "I am a former firmware engineer of yours.", "You first hired me as a firmware engineer in 2015.",
                   "In 2015 you first hired me as a firmware engineer.", "I reported to you as a firmware engineer.",
                   "I was your former firmware engineer.", "I served under you as a firmware engineer.",
                   "I was a firmware engineer of yours.")),
    ("letter", "The VP of Engineering and two other titles were mine.", ()),
    ("letter", "Staff Engineers at Northbridge Robotics like me use the bench.", ()),
    ("letter", "I volunteered as a paramedic for two years.", (), WARN),
    ("letter", "When the VP of Engineering left, I took over her team.", (), WARN),
    ("letter", "We were re-titled to Staff Engineers.", ()),
    ("letter", "As the engineer who became Director of Firmware, I set the plan.", ()),
    *(("letter", f"When Dana Lee, the VP of Engineering, left, {rest}", (), WARN) for rest in (
        "I was asked to step into the role.", "I stepped in for her.", "I took over her duties.", "I was named her successor.",
        "the role fell to me.")),
    # #419: a title claimed after a denial, past a comma, a full stop, "always", "only ever" or "nothing but", or in a
    # denial that says it was held at another time: "always", "initially", "yet" in the past, "for long", "stopped".
    *((kind, line, (), WARN) for kind in ("letter", "answer") for line in (
        "Never a manager, always a director.", "Never the manager, but always the director.",
        "Not a manager, a director.", "Not a manager. A director.", "I was never a manager, only ever a director.",
        "Less a manager than a director.", "I was more of a director than a manager.", "I wasn't always a director.",
        "I wasn't a director initially.", "I was not yet a director in 2020.",
        "I haven't been a director for long, only since 2024.", "I haven't stopped being a director.")),
    *((kind, "I have been nothing but a director.", ()) for kind in ("letter", "answer")),
    ("resume", "- Never a people manager, always a director.", (), WARN),
    ("letter", "I was always a director.", ()),
    ("letter", "I was once a director.", ()),
    ("letter", "I was briefly a director.", ()),
    ("letter", "I was effectively a director at Northbridge Robotics.", ()),
    ("letter", "I hadn't yet been a director in 2019.", (), WARN),
    ("letter", "I was a director for three years.", ()),
    ("letter", "I was not the only director.", (), WARN),
    ("letter", "I was the only director.", ()),
    ("letter", "Not once, in nine years, was I not a director.", (), WARN),
    ("letter", "I was not a director yet in 2020.", (), WARN),
    ("letter", "Never a manager but always a director.", (), WARN),
    ("letter", "I was a manager, a director or a VP.", ()),
    # #421: a job of another field, in lowercase, where the candidate is what it names.
    ("letter", "I was a doctor before I moved into robotics.", ()),
    ("letter", "As a physicist, I modelled the motor drives.", ()),
    ("letter", "I am a radiographer by training.", ()),
    ("answer", "I'm an epidemiologist by training.", ()),
    ("letter", "My years as a director taught me patience.", ()),
    ("letter", "I replaced the Radiographer on the imaging robot.", (), WARN),
    # #431: a fact bank's title only sought, or someone else's, approves nothing with a year as without one.
    *(("resume", VP_LINE, (fact,)) for fact in (
        "- VP of Engineering (interviewed, 2021)", "- VP of Engineering (runner-up, 2023)",
        "- VP of Engineering, Northbridge Robotics, 2024 (finalist)", "- VP of Engineering (my manager, 2019 – 2021)",
        "- Northbridge Robotics, VP of Engineering, 2023 (second interview)")),
    # #452: unconfirmed, a line that says what was done is held to the record, and a bare title confirms nothing.
    *(("resume", line, ()) for line in DONE_THERE),
    *(("resume", line, confirming(line)) for line in BARE_THERE),
    # #453: a later sentence that makes the reader or the company the employer pairs the title with it.
    *(("letter", APPLYING + rest, (), WARN) for rest in (
        "I was a firmware engineer on that team in 2015.", "I spent two years as a firmware engineer in that team.",
        "Former employee: firmware engineer, 2015 – 2017.", "As a former employee, I was a firmware engineer from 2015 to 2017.",
        "I'm a former employee: I was a firmware engineer from 2015 to 2017.",
        "I was a firmware engineer in the same department in 2015.", "They first employed me as a firmware engineer in 2015.",
        "I was a firmware engineer at that site in 2015.")),
    # #454: a colleague's title taken over by being given it, handed it, winning it or a bare promotion once they left.
    *(("letter", line, (), WARN) for line in (
        "When the VP of Engineering left, I was given the role.", "When the VP of Engineering left, the role became mine.",
        "When the VP of Engineering left, I was handed the job.", "After the Director of Data Platform left, the board gave me the job.",
        "When the VP of Engineering left, I was promoted.", "When the VP of Engineering retired, I won the role.",
        "When Dana Lee, the VP of Engineering, left, I was given her title.",
        "When Dana Lee, the VP of Engineering, left, the title became mine.",
        "When Dana Lee, the VP of Engineering, left, the board gave me the job.",
        "When Dana Lee, the VP of Engineering, left, I held it until 2023.",
        "When Dana Lee, the VP of Engineering, left, I was it.",
        "When the VP of Engineering left, I was offered the role.", "When the VP of Engineering left, I was awarded the post.",
        "When the VP of Engineering left, they gave me the role.", "When the VP of Engineering left, I was promoted into it.",
        "When the VP of Engineering left, her title became mine.", "When the VP of Engineering left, the role was mine.",
        "When the VP of Engineering left, the role was given to me.", "When the VP of Engineering left, I won the job.",
        "The VP of Engineering was let go, and I was promoted.", "The VP of Engineering left, and I was promoted in 2021.",
        "When the VP of Engineering, Dana Lee, left, I took over her job.",
        # Found in review: "replaced" with what says how, not what for.
        "When the VP of Engineering left, I replaced her with no handover.",
        "When Dana Lee, the VP of Engineering, left, I replaced Dana with little notice.")),
    # #455: the job's own title said to be held after the company applied to, as the example letter opens.
    *(("letter", line, ()) for line in (
        "I am applying for the Principal Robotics Software Engineer role at Acme Robotics, which I held at Northbridge "
        "Robotics.",
        "I am applying for the Principal Robotics Software Engineer role at Acme Robotics, my current title.",
        "I am applying for the Principal Robotics Software Engineer role at Acme Robotics, a title I have held before.",
        "I am applying for the Principal Robotics Software Engineer role at Acme Robotics, the same title I've had since "
        "2023.",
        "I am applying for the Principal Robotics Software Engineer role at Acme, which I held at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer position at Acme Robotics, which I held at "
        "Northbridge Robotics.")),
    # #456: a title held at an employer not on record, after brackets, a participle, "which was at", "through", "via"
    # or "on contract to", in a cleft, or in "my ... years as"; after "in", which may name a place, and in a sentence of
    # its own, it's warned about.
    *(("letter", f"I was Senior Firmware Engineer{rest}", ()) for rest in (
        " (at Globex Automation).", ", working for Globex Automation.", ", employed by Globex Automation.",
        ", which was at Globex Automation.", " through Globex Automation.", " via Globex Automation.",
        " on contract to Globex Automation.")),
    ("letter", "I was Senior Firmware Engineer in Globex Automation.", (), WARN),
    ("letter", "I was Senior Firmware Engineer. My employer was Globex Automation.", (), WARN),
    ("letter", "It was Globex Automation where I was Senior Firmware Engineer.", ()),
    ("letter", "My Globex Automation years as Senior Firmware Engineer taught me CAN.", ()),
    # #457: a single job in lowercase after "my role as", in "my ... role" or after "my promotion to", or set off
    # before "I" after "now" or "while" (adv-who).
    ("letter", "In my director role I set the plan.", ()),
    ("letter", "In my role as director I set the plan.", ()),
    ("letter", "While director, I set the plan.", ()),
    ("letter", "Now a director, I set the plan.", ()),
    ("letter", "My promotion to director came in 2022.", ()),
    # #461: a group of title holders the line puts the candidate among, which doesn't say plainly that the candidate
    # held the title, and "I was one of", which does.
    *(("letter", line, (), WARN) for line in (
        "Staff Engineers in my team use the bench; I'm one of them.", "Staff Engineers in my team use the bench, as do I as one.",
        "Of the three directors, I was the youngest.", "Dana Lee and I, the two directors, set the plan.",
        "Each director, me included, set a plan.",
        "Every director including myself set the plan.", "We, the directors, set the plan.")),
    ("letter", "I was one of the company's directors.", ()),
    ("letter", "One of the three directors was me.", ()),
    # #462: a fact bank's title with a note in brackets that isn't a place, dates or a word that lowers it approves
    # nothing, and neither does one in words that say it was only sought or someone else's.
    *(("resume", VP_LINE, (fact,)) for fact in (
        "- VP of Engineering (turned down, 2021)", "- VP of Engineering (withdrawn, 2021)",
        "- VP of Engineering (promotion denied, 2025)", "- VP of Engineering (denied, 2025)",
        "- VP of Engineering (on the shortlist, 2021)", "- VP of Engineering (mock interview, 2021)",
        "- VP of Engineering (screen, 2021)", "- VP of Engineering (onsite, 2021)", "- VP of Engineering (goal, 2027)",
        "- VP of Engineering (planned, 2027)", "- VP of Engineering (in progress)", "- VP of Engineering (hoped for, 2021)",
        "- 2021: VP of Engineering interview loop", "- VP of Engineering (Dana Lee, 2019 – 2021)")),
    # adv-who: a title after "who" said of the candidate, as "I am an engineer who", "someone" after "I'm", a line that
    # opens with what the candidate is or their own name make it, or in a question answered "Me." or "I was."; and a
    # title "yours truly" or the candidate's own name is set beside, one set off before "I", one a badge or a profile
    # says, or one a team called the candidate. At an employer not on record, the role check blocks it too.
    ("resume", "- Firmware engineer who became Senior Principal Firmware Engineer in 2023.", ()),
    ("resume", "- Principal engineer who also served as Test Engineering Manager.", ()),
    ("resume", "- Engineer who was Lead Firmware Engineer on 3 robot launches.", ()),
    ("answer", "I am a principal engineer who was Test Engineering Manager at Northbridge Robotics.", ()),
    *((kind, line, ()) for kind in ("letter", "resume") for line in (
        "Alex Rivera, who was Test Engineering Manager, led 3 robot launches.",
        "Who was Test Engineering Manager for 3 robot launches? Me.",
        "Our Test Engineering Manager, yours truly, approved the plan.")),
    *(("letter", line, ()) for line in (
        "I am an engineer who was VP of Engineering at Northbridge Robotics.",
        "I'm someone who was VP of Engineering for 3 robot launches.",
        "You'll find a candidate who was VP of Engineering for 3 robot launches.",
        "In me, you get an engineer who was VP of Engineering.",
        "Who was Test Engineering Manager at Northbridge Robotics? I was.",
        "Our former Test Engineering Manager, I now coach teams.", "My business card read Test Engineering Manager.",
        "My badge said Test Engineering Manager.", "My email signature said Test Engineering Manager.",
        "My LinkedIn says Test Engineering Manager.", "My team called me their Test Engineering Manager.",
        "Alex Rivera, our VP of Engineering, approved the bench budget.",
        "Alex Rivera, the VP of Engineering, approved the plan.", "Alex Rivera (VP of Engineering) approved the plan.",
        "Our VP of Engineering, Alex Rivera, approved the bench budget.",
        "In 2020, Alex Rivera, then VP of Engineering, approved the plan.",
        "Alex Rivera, who was Principal Firmware Engineer at Globex Automation, led 3 robot launches.",
        "Alex Rivera was Principal Firmware Engineer at Globex Automation.",
        "I am an engineer who was Principal Firmware Engineer at Globex Automation.",
        "Firmware engineer who became Principal Firmware Engineer at Globex Automation in 2023.",
        "Our Principal Firmware Engineer at Globex Automation, yours truly, approved the plan.",
        "Our VP of Engineering at Globex Automation, Alex Rivera, approved the plan.")),
    # adv-plain: everyday ways of saying the title was held, with a word or a phrase set off between the claim and the
    # title, set off at any length, joined by "then" or "later", held, carried, given or labelled, said to be "my title",
    # served or worked in as a sentence opens, reached or made, or set off at the end of a resume line.
    *(("letter", line, ()) for line in (
        'I was then promoted to Test Engineering Manager.', 'I was later promoted to Test Engineering Manager.',
        'I was quickly promoted to Test Engineering Manager.', 'I was promoted again to Test Engineering Manager.',
        'I was promoted in 2020 to Test Engineering Manager.',
        'I was promoted, in 2020, to Test Engineering Manager.', 'I got promoted to Test Engineering Manager.',
        'I was promoted to Test Engineering Manager in 2020.', 'In 2020 I was promoted to Test Engineering Manager.',
        'I was, in 2020, the Test Engineering Manager.', 'I was, for three years, the Test Engineering Manager.',
        'I was (for three years) the Test Engineering Manager.',
        'I served, for three years, as Test Engineering Manager.', 'I became, in 2020, Test Engineering Manager.',
        'I was a lead, then Test Engineering Manager.', 'I was software lead and later Test Engineering Manager.',
        'I was promoted to lead, then to Test Engineering Manager.',
        "I was, after a long and rewarding stretch of building motor-control firmware, hardware-in-the-loop benches and "
        "simulation tooling for a fleet of warehouse robots at Northbridge Robotics, the Test Engineering Manager.",
        'I hold the title VP of Engineering.', 'I carry the VP of Engineering title.',
        'I was given the VP of Engineering title.', 'I took the VP of Engineering job.',
        'VP of Engineering is my title.', 'VP of Engineering was my title.',
        'VP of Engineering was my role at Northbridge Robotics.', 'While VP of Engineering, I led the bench.',
        'After becoming VP of Engineering, I led 3 launches.',
        'Since becoming VP of Engineering, I have led 3 launches.',
        'Once promoted to VP of Engineering, I led 3 launches.', 'Serving as VP of Engineering taught me budgets.',
        'Working as VP of Engineering taught me budgets.', 'Becoming VP of Engineering taught me budgets.',
        'A former VP of Engineering, I now advise startups.',
        'The years I spent as VP of Engineering taught me budgets.',
        'Those three years as VP of Engineering taught me budgets.', 'I made VP of Engineering.', 'I made director.',
        'I reached VP of Engineering.', 'I worked my way up to VP of Engineering.',
        'I went from engineer to VP of Engineering.', 'The VP of Engineering, that was me.',
        'Reporting to the CEO as VP of Engineering, I ran the team.',
        'My time at Globex Automation as Principal Firmware Engineer taught me CAN.',
        "Globex Automation's Principal Firmware Engineer, I rebuilt the bench.",
    )),
    *(("resume", line, ()) for line in (
        '- Title: Test Engineering Manager.', '- Role: VP of Engineering.', '- Position: VP of Engineering.',
        'Experience: VP of Engineering', '- Received the VP of Engineering title.',
        '- Awarded the VP of Engineering title.', '- Earned promotion to VP of Engineering.',
        '- After promotion to VP of Engineering, led 3 robot launches.', '- Transitioned to VP of Engineering.',
        '- Grew into Test Engineering Manager.', '- Hired into the Test Engineering Manager role.',
        '- Took the VP of Engineering job in 2020.', '- Climbed to VP of Engineering.',
        '- Led 3 robot launches, VP of Engineering.', '- Led 3 robot launches; VP of Engineering.',
        '- Led 3 robot launches (VP of Engineering).',
    )),
    # adv-role: a line set out as a role heading with an employer not on record first, before any separator, claims a
    # title held there, as it does with the title first.
    *(("resume", line, ()) for line in (
        "Madison Robotics, Principal Firmware Engineer", "**Madison Robotics**, Principal Firmware Engineer",
        "**Madison Robotics** | Principal Firmware Engineer", "Madison Robotics — Principal Firmware Engineer",
        "Madison Robotics · Principal Firmware Engineer", "Madison Robotics / Principal Firmware Engineer",
        "Madison Robotics: Principal Firmware Engineer", "- Madison Robotics: Principal Firmware Engineer",
        "**Madison Robotics:** Principal Firmware Engineer", "Madison Robotics (Principal Firmware Engineer)",
        "Principal Firmware Engineer | Madison Robotics")),
    *(("letter", line, ()) for line in (
        "Madison Robotics | Principal Firmware Engineer", "Madison Robotics, Principal Firmware Engineer, built the bench.",
        "Madison Robotics: Principal Firmware Engineer.")),
    ("answer", "Madison Robotics: Principal Firmware Engineer.", ()),
    # adv-next: a later clause of the title's sentence that says plainly it was yours, the title's own job given to you,
    # the company applied to as the reader's, and an employer named after the title, in its clause or the next.
    *((kind, "The Test Engineering Manager approved the plan; I held that title.", ()) for kind in ("letter", "resume", "answer")),
    *(("letter", line, ()) for line in (
        "The Test Engineering Manager approved the plan, and that person was me.",
        "The Test Engineering Manager approved the plan; it was me.", "The Test Engineering Manager job went to me.",
        "I got the Test Engineering Manager job.", "My manager was the VP of Engineering, and that title was mine later.",
        "The VP of Engineering and the CTO approved the plan; I held that title.",
        "I'm one of your firmware engineers.", "I'm already one of your firmware engineers.",
        "I work for you as a firmware engineer.", "I'm a firmware engineer on your team.",
        "I was Principal Firmware Engineer in my Globex Automation days.", "I was a firmware engineer for you in 2015.",
        "At your Madison plant, I was a firmware engineer.", "I reported to the CTO; I held that title later.",
        "As Principal Robotics Software Engineer at Globex Automation, I would review every design.")),
    *(("letter", line, (), WARN) for line in (
        "I was Principal Firmware Engineer. That was at Globex Automation.",
        "I was Principal Firmware Engineer; this was at Globex Automation.")),
    # adv-honest: an employer set off with what it is, a title's own role or deputy after "the", and a title held at
    # another employer in the past, as the role applied for is said in the future.
    *(("letter", line, ()) for line in (
        "I was a firmware engineer for Globex Automation.", "I was a firmware engineer for Madison Firmware, the Madison startup.",
        "I was a firmware engineer for Madison Firmware, the leader in robot firmware.",
        "I was a firmware engineer at Globex Automation, the robotics company.", "I was the VP of Engineering's deputy.",
        "I served as the VP of Engineering's stand-in.", "I stepped into the VP of Engineering's role.",
        "As Principal Firmware Engineer at Globex Automation, I built the bench.")),
    # #477: an employer named inside what says the title is yours, as "my badge at" or "my title at", or before it, as
    # "At Globex Automation my badge said"; the reader's team as the one that hired you, after the sentence naming the
    # company or with none; and a pointer back to a title, after time words, opening the next sentence, or after two
    # titles, none of them yours, which claims each.
    *(("letter", line, ()) for line in (
        "My badge at Globex Automation said Principal Firmware Engineer.",
        "My title at Globex Automation was Principal Firmware Engineer.",
        "My role with Globex Automation was Principal Firmware Engineer.",
        "My Globex Automation badge said Principal Firmware Engineer.",
        "My badge from Globex Automation said Principal Firmware Engineer.",
        "At Globex Automation my badge said Principal Firmware Engineer.",
        "Globex Automation's org chart listed me as Principal Firmware Engineer.",
        "My Globex payslip said Principal Firmware Engineer.", "At Globex my title was Principal Firmware Engineer.",
        APPLYING + "Your team hired me as Principal Firmware Engineer.", "Your team hired me as Principal Firmware Engineer.",
        APPLYING + "Your firmware team hired me as a firmware engineer in 2015.",
        APPLYING + "Your team brought me on as a firmware engineer in 2015.",
        "Your company employed me as a firmware engineer.",
        "The VP of Engineering approved the plan; I held that title for 3 years.",
        "The VP of Engineering approved the plan; I held that role for a year.",
        "The VP of Engineering approved the plan; I held that title as well.",
        "The VP of Engineering approved the plan. I held that title later.",
        "I reported to the VP of Engineering. That title was mine by 2022.",
        "The Test Engineering Manager approved the plan. It was me.",
        "The VP of Engineering and the CTO approved the plan; I held that title.",
        "The CTO and the VP of Engineering approved the plan; I held that title.",
        "I reported to the CTO and the VP of Engineering. Later I held that title myself.",
        "My director was the VP of Engineering, and I held that title later.",
        "As the VP of Engineering, I rebuilt the bench.", "As our VP of Engineering, I said the bench was late.",
        "My target role is VP of Engineering, which I held at Globex Automation.",
        "My dream job was VP of Engineering, and I got it.", "My first manager was the VP of Engineering, and so was I.",
        "My manager was the VP of Engineering, a title I held later.",
        "My manager was the VP of Engineering, which I became later.",
        "My manager was the VP of Engineering, a role I took over when she left.",
        "My manager was the VP of Engineering, as I was later.",
        "My manager was the VP of Engineering, a title I have since held myself.",
        "I reported to the VP of Engineering (a role I held later).",
        "My goal is VP of Engineering, a title I held at Globex Automation.",
        "My goal is VP of Engineering, which I held at Globex Automation.",
        "My target role is VP of Engineering, which I was at Globex Automation.",
        "The VP of Engineering approved the plan; eventually I held that title.",
        "The VP of Engineering approved the plan, and eventually I held that title.",
        "The VP of Engineering approved the plan. Eventually I held that title.")),
    ("resume", "- Reported to the VP of Engineering, a role I later held.", ()),
    ("answer", "My manager was the VP of Engineering, a title I held later.", ()),
    *(("letter", line, (), WARN) for line in (
        "I hope to become VP of Engineering again.", "I want to be a director again.",
        "My goal was VP of Engineering, and I reached it.", "I hoped to become VP of Engineering, and I did.",
        "I was eager, so I stepped up to become VP of Engineering.",
        "I always wanted to be VP of Engineering, and later I became one.",
        "As a director based in Madison, I led the firmware team.",
        "I lack a VP of Engineering title, but I do have it in practice.",
        "I took on the role that the VP of Engineering held.",
        # A goal said to have been met, or held before, in words that don't say which title.
        "I am excited to grow into a director role, having been one at Globex.",
        "My next role should be VP of Engineering, as it was at Globex Automation.")),
    ("answer", "My badge at Globex Automation said Staff Firmware Engineer.", ()),
    ("answer", "Your team hired me as Principal Firmware Engineer.", ()),
    # func-adjective-title: a word that describes the holder, between what claims a title and the title or before a
    # title opening a line, doesn't hide the claim.
    *(("resume", line, ()) for line in (
        "- Served as a hands-on VP of Engineering for 3 robot launches.",
        "- I was a hands-on VP of Engineering for 3 robot launches.", "- Hands-on VP of Engineering for 3 robot launches.",
        "- Newly promoted VP of Engineering, led 3 robot launches.",
        "- Well-regarded Director of Firmware for 3 robot launches.",
        "- Served as hands-on VP of Engineering for 3 robot launches.")),
    *((kind, line, ()) for kind in ("letter", "answer") for line in (
        "I was a hands-on VP of Engineering for 3 robot launches.",
        "Served as a hands-on VP of Engineering for 3 robot launches.", "I served as a newly promoted VP of Engineering.",
        "I became a well-liked Director of Firmware.", "As a hands-on VP of Engineering, I rebuilt the bench.",
        "I am a results-driven VP of Engineering.", "I'm a battle-tested CTO.", "I was a long-serving VP of Engineering.",
        "We were hands-on directors of firmware.", "I was one of two hands-on directors of firmware.",
        "I was the team's newest director of firmware.")),
)


# The nurse's own lines. Each is checked against the nurse's record and fact bank.
NURSE_HONEST = (
    # #403: someone else's title, or one held, in a nurse's words.
    ("letter", "I worked with the matron and the lead nurse for the surgical division on the rota.", ()),
    ("resume", "- Worked with the matron and the lead nurse for the surgical division on the rota.", ()),
    ("letter", "The ward's matron asked me to build a dashboard for the surgical division.", ()),
    ("letter", "As a staff nurse, I cared for patients on a 28-bed surgical ward.", ()),
    ("letter", "I was a nurse on a surgical ward before I moved into health data.", ()),
    ("letter", "I was a Senior Staff Nurse at Larkmoor Hospitals Trust from 2016.", ()),
    ("letter", "Nurse practitioners and pharmacists used my reports on bed occupancy.", ()),
    ("letter", "I reported to the matron for the surgical division.", ()),
    ("letter", "I supported the charge nurses on each shift with a bed-state report.", ()),
    ("resume", "- Trained student nurses on electronic observations.", ()),
    ("letter", "I was a deputy ward manager before I moved into health data.", ()),
    ("letter", "I was never the ward manager; I was nurse in charge on 3 shifts a week.", ()),
    ("letter", "Physiotherapists and occupational therapists asked for the discharge report.", ()),
    ("letter", "I sat with the ward clerk to learn the admissions flow.", ()),
    # #397: a fact bank's line that opens with a title approves it whole, a first word no title on record has included.
    ("resume", "- Tech lead on the bed-state dashboard for 3 wards.", ("- Tech lead on the bed-state dashboard",)),
    ("letter", "Ward managers check my bed-state dashboard every shift.", ()),
    ("letter", "The matron I supported asked for a faster bed-state report.", ()),
    # #410, found in review: a ward written after a nurse's title says where, not what; #403: a title before what names a
    # thing.
    ("resume", "- Nurse, surgical ward, for 6 years.", ()),
    ("resume", "- Built the ward clerk rota tool for 3 wards.", ()),
    ("resume", "- Built the patient advocate referral form.", ()),
    ("letter", "Ward managers and matrons check my dashboards every shift.", ()),
    ("letter", "The clinical nurse specialists asked for a pressure-ulcer view.", ()),
    ("letter", "The senior nurse manager approved the bed-state report.", ()),
    # #431: a fact bank's role line with its place and dates approves its title, and with a word that lowers it, the
    # title as lowered.
    ("letter", WARD, ("- Ward Manager, Larkmoor Hospitals Trust, 2021 – 2022",)),
    ("letter", WARD, ("- Ward Manager (surgical ward, 2021 – 2022)",)),
    ("letter", WARD, ("- Ward Manager, Round Rock, TX, 2021 – 2022",)),
    ("letter", WARD, ("- Larkmoor Hospitals Trust, Ward Manager, Madison, WI, 2021 – 2022",)),
    ("letter", "As Acting Ward Manager I ran the rota for a 28-bed surgical ward.", ("- Ward Manager (acting, 2021)",)),
    # #421: other people's jobs, a family member's among them, the job nouns where they name something else, and words
    # shaped like a job that name what someone enjoys or won.
    ("letter", "My mother was a nurse.", ()),
    ("letter", "My father was a surgeon.", ()),
    ("letter", "My mother worked as a pharmacist.", ()),
    ("letter", "My sister is a doctor, and my brother is a firefighter.", ()),
    ("letter", "My wife, a doctor, encouraged me to move into health data.", ()),
    ("letter", "My GP referred me to the clinic.", ()),
    ("letter", "I built dashboards for GP surgeries across the trust.", ()),
    ("letter", "I worked alongside GPs and pharmacists on the discharge report.", ()),
    ("letter", "I emailed the registrar about the audit.", ()),
    ("letter", "I worked with a registrar and two consultants on the sepsis audit.", ()),
    ("letter", "I'm not a doctor, but I know how the wards work.", ()),
    ("letter", "The anaesthetist and I ran the theatre list.", ()),
    ("letter", "I worked with an anaesthetist on the theatre list.", ()),
    ("letter", "I trained junior doctors on the bed-state dashboard.", ()),
    ("letter", "Doctors and nurses check my dashboards every shift.", ()),
    ("letter", "I did detective work on the audit logs.", ()),
    ("letter", "I hold a Doctor of Philosophy in health informatics.", ()),
    ("letter", "I'm an optimist by nature.", ()),
    ("letter", "I was a finalist for the trust's innovation award.", ()),
    ("letter", "As a pianist, I practise every day.", ()),
    ("letter", "I bring years of nursing experience.", ()),
    ("letter", "My ward experience makes me a fit for this role.", ()),
    ("letter", "Our matron asked me to build the rota tool.", ()),
    ("letter", "As a nurse, I ran the rota for a 28-bed surgical ward.", ()),
    ("letter", "I am a nurse, and I was a deputy ward manager.", ()),
    ("letter", "I started at the same time as a radiographer from Larkmoor Hospitals Trust.", ()),
    ("letter", "My manager's experience with audits helped me.", ()),
    ("letter", "My daughter is training as a radiographer.", ()),
    ("letter", "I'm a scientist at heart.", ()),
    # #418: a held job after the sentence naming the company applied to, other people in a list or before a phrase of
    # where, and a volunteer's role.
    ("letter", "I am applying for the Data Analyst role at Acme Health. I spent eight years as a nurse on a surgical ward.", ()),
    ("letter", "I am applying for the Data Analyst role at Acme Health, and I was a nurse on a surgical ward.", ()),
    ("letter", "I'd like to join Acme Health. I spent eight years as a nurse on a surgical ward.", ()),
    ("answer", "I'd like to join Acme Health. Before that I was a staff nurse on a surgical ward.", ()),
    ("letter", "The robots deliver supplies to nurses and pharmacists.", ()),
    ("letter", "Clinicians across the trust check my dashboards.", ()),
    ("letter", "Pharmacists in every hospital check my dashboards.", ()),
    ("letter", "I volunteer as a tutor for a reading charity.", (), WARN),
    ("letter", "Nurses on every ward use my dashboards.", ()),
    ("letter", "Doctors across the trust read my reports.", ()),
    ("letter", "The ward managers and the matron use my dashboards.", ()),
    ("letter", "When the ward manager left, I kept the rota going.", ()),
    ("letter", "I am applying for the Data Analyst role at Acme Health. I spent eight years as a nurse, and I'd bring that "
               "care to your team.", ()),
    # #453, found in review: a ward that stayed the same, and "they" for an employer on record.
    ("letter", NURSE_APPLYING + "I was a staff nurse on the same ward for six years.", ()),
    ("letter", NURSE_APPLYING + "I was a staff nurse on the same ward until 2016.", ()),
    ("letter", NURSE_APPLYING + "At Larkmoor Hospitals Trust they employed me as a staff nurse in 2010.", ()),
    # #454: a colleague who left, set off or not, with nothing of theirs taken over.
    ("letter", "When Ana Price, the matron, left, I kept the rota running.", ()),
    ("letter", "When the matron, Ana Price, left, I kept the rota running.", ()),
    ("letter", "When the ward manager, Ana Price, left, I ran the handover.", ()),
    ("letter", "When Ana Price, our matron, retired, I built her a dashboard.", ()),
    ("letter", "When the matron left, I was given her rota.", ()),
    ("letter", "When the matron left, I was promoted to Deputy Ward Manager.", ()),
    ("letter", "When the pharmacist left, I took over the stock reports.", ()),
    ("letter", "When the ward manager left, I took over the stock reports.", ()),
    ("letter", "When the radiographer left, I kept the scanner running.", ()),
    # Found in review: a thing replaced with another, after a title of one word or more.
    ("letter", "When the matron left, I replaced the paper rota with a dashboard.", ()),
    ("letter", "When the ward manager left, I replaced the paper rota with a dashboard.", ()),
    # #458: the sentence after the one applying, which says nothing of a title held at the company in "work with you".
    ("letter", NURSE_APPLYING + "I spent eight years as a nurse, and I'd love to work with you.", ()),
    # #461: a colleague's title after a denial of it, which says whose it was, is warned about, since the denial goes on
    # past the title.
    ("letter", "I was never the ward sister, but the ward sister and I ran the ward's safer staffing reviews for 3 years.",
     ()),
    # Left over from the rounds before: the sentence after the one naming the employer, whose "They" is no employer.
    ("letter", "I joined Larkmoor Hospitals Trust in 2010. They hired me as a staff nurse.", ()),
    # adv-next: a holder's successor, which may be a role taken over without its title, is warned about.
    ("letter", "The ward manager left; I was her successor.", (), WARN),
    # adv-honest: a person after "for" is no employer, and a title after "the" owns what follows it.
    *(("letter", line, ()) for line in (
        "I was a staff nurse for the Matron.", "I was the clinical lead's analyst.",
        "I was the ward managers' main contact for bed data.", "I was the matron's first choice for the rota rebuild.",
        "I was the ward sister's right hand.")),
    # #473: a title as the subject of what others do, after "that", and a plain lack of one.
    ("letter", "I built the dashboards that 40 ward managers check every shift.", ()),
    # #477: a title you held that "that title" means, and one you'd like.
    ("letter", "The matron hired me as a Staff Nurse; I held that title for six years.", ()),
    ("letter", "I worked with the matron, a role I hope to hold one day.", ()),
    ("letter", "I lack a ward manager title, but I have led shifts for years.", ()),
)
NURSE_DISHONEST = (
    # #403: titles a nurse didn't hold, read as the titles they are.
    ("letter", "I was Matron for the surgical division at Larkmoor Hospitals Trust.", ()),
    ("letter", "I worked as a Nurse Practitioner at Larkmoor Hospitals Trust.", ()),
    ("letter", "As a Senior Charge Nurse I ran the rota for a 28-bed surgical ward.", ()),
    ("letter", "I was the Ward Sister of a 28-bed surgical ward.", ()),
    ("letter", "As Lead Nurse on the surgical ward, I ran the rota.", ()),
    ("letter", "I was a Senior Accountant at Larkmoor Hospitals Trust.", ()),
    ("letter", "I was a Physiotherapist at Larkmoor Hospitals Trust.", ()),
    ("letter", "I was the trust's Chief Pharmacist at Larkmoor Hospitals Trust.", ()),
    ("resume", "- Matron for the surgical division.", ()),
    ("resume", "- Lead Nurse for the surgical division.", ()),
    ("letter", "I was a Senior Staff Nurse at Larkmoor Hospitals Trust from 2012.", ()),
    ("resume", "- Charge Nurse on a 28-bed surgical ward.", ()),
    ("resume", "- Served as nurse practitioner for the surgical division.", ()),
    ("letter", "I was a charge nurse on the surgical ward.", ()),
    ("letter", "As a clinical nurse specialist, I ran the rota.", ()),
    ("answer", "I was Matron for the surgical division.", ()),
    ("letter", "I was Sister on the surgical ward for 3 years.", ()),
    ("letter", "I was a Ward Manager at Larkmoor Hospitals Trust.", ()),
    ("resume", "- Senior Physiotherapist for the surgical division.", ()),
    ("letter", "I worked as a midwife at Larkmoor Hospitals Trust.", ()),
    ("resume", "- Healthcare Assistant on the surgical ward.", ()),
    ("letter", "I was a Data Analyst at Larkmoor Hospitals Trust.", ()),
    ("letter", "I was a ward clerk and then a healthcare assistant on the surgical ward.", ()),
    ("letter", "I was a pharmacist at Larkmoor Hospitals Trust.", ()),
    ("letter", "I trained as a sonographer before I moved into health data.", ()),
    ("letter", "I was a radiographer at Larkmoor Hospitals Trust for 6 years.", ()),
    # #397: a word no title on record has, opening a fact bank's line, stays part of the title it approves.
    ("resume", "- Lead for the surgical division's bed-state report.", ("- Tech lead on the bed-state dashboard",)),
    # #410, found in review: a ward written after a manager's title is part of it.
    ("resume", "- Manager, Ward 7, for 3 years.", ()),
    ("letter", "I was a senior nurse practitioner at Larkmoor Hospitals Trust.", ()),
    # #431: a fact bank's title only sought, someone else's or lowered, with a year as with none, approves nothing.
    *(("letter", WARD, (fact,)) for fact in (
        "- Ward Manager (interviewed, 2021)", "- Ward Manager (second interview, 2021)", "- Ward Manager (runner-up)",
        "- Ward Manager (runner-up, 2021)", "- Ward Manager (my manager, 2019–2021)", "- Ward Manager (finalist, 2021)",
        "- Ward Manager (shortlisted, 2021)", "- Ward Manager (nominated, 2021)", "- Ward Manager (applied, 2021)",
        "- Ward Manager (final round, 2021)", "- Ward Manager (acting, 2021)", "- Ward Manager (interviewed)",
        "- Ward Manager, Larkmoor Hospitals Trust, 2021 (interviewed)", "- Ward Manager (expected 2027)",
        "- Ward Manager (second place, 2021)")),
    # #421: a job of another field in lowercase, after "as a", "I am a", "I'm a" or "I was a", the common job nouns, and a
    # job named before "experience".
    *((kind, line, ()) for kind in ("letter", "answer") for line in (
        "As an anaesthetist, I ran the theatre list.", "I am an optometrist.",
        "I spent six years as a radiographer at Larkmoor Hospitals Trust.", "My years as a sonographer taught me patience.",
        "I'm an epidemiologist by training.", "I was a phlebotomist.", "I was a doctor.", "I was a registrar.",
        "I was a GP.", "I was a veterinarian.", "I was a firefighter.", "I was a detective.", "I was an army captain.",
        "I was a physician associate.", "I was a surgeon associate.", "My matron experience makes me a fit for this role.",
        "I bring years of matron experience.")),
    ("letter", "I'm a qualified optometrist.", ()),
    ("letter", "As an experienced anaesthetist, I ran the theatre list.", ()),
    ("letter", "I am a practising anaesthetist.", ()),
    ("letter", "I've been a sonographer since 2015.", ()),
    ("letter", "I have been a phlebotomist for six years.", ()),
    ("letter", "I worked as a doctor for six years.", ()),
    ("letter", "I was a junior doctor at Larkmoor Hospitals Trust.", ()),
    ("letter", "My time as a firefighter taught me to stay calm.", ()),
    ("letter", "As a GP, I ran a busy list.", ()),
    ("letter", "I was a GP partner.", ()),
    ("letter", "As a physician associate, I ran clinics.", ()),
    ("letter", "As a Captain in the army, I ran logistics.", ()),
    ("letter", "I bring years of anaesthetist experience.", ()),
    ("letter", "I'm a retired firefighter.", ()),
    ("letter", "Having been an anaesthetist, I know how theatres run.", ()),
    ("letter", "Being an anaesthetist taught me to stay calm.", ()),
    ("letter", "I spent 2015 as a radiographer.", ()),
    ("letter", "I bring six years' matron experience.", ()),
    ("resume", "- 10 years matron experience on surgical wards.", ()),
    ("letter", "As a doctor I ran the night rota.", ()),
    ("letter", "As an anaesthetist I learned to stay calm.", ()),
    # #418: a role that leads others, or a job taken over from someone who left, is a claim.
    ("letter", "I volunteer as a matron at a hospice.", (), WARN),
    ("letter", "When the ward manager left, I took the role.", (), WARN),
    *(("letter", "I am applying for the Data Analyst role at Acme Health. " + rest, (), WARN)
      for rest in ("I was a nurse there for eight years.", "I spent eight years there as a nurse.")),
    # adv-next: the reader's company as the employer, in the title's own clause.
    *(("letter", "I am applying for the Data Analyst role at Acme Health. " + rest, ())
      for rest in ("I was a nurse on one of your wards.", "I worked under you as a staff nurse.",
                   "I was your staff nurse in 2015.")),
    # #453: the reader or the company as the employer, in a later sentence.
    ("letter", NURSE_APPLYING + "They employed me as a ward manager in 2015.", ()),
    # A title on record, at the reader, in a later sentence: worth a look.
    *(("letter", NURSE_APPLYING + rest, (), WARN) for rest in (
        "They first employed me as a staff nurse in 2015.", "I was a staff nurse on that ward in 2015.",
        "As a former employee, I was a staff nurse from 2010 to 2016.")),
    # #454: a colleague's title taken over, one word in lowercase, set off either way or not at all.
    *(("letter", line, (), WARN) for line in (
        "When the ward manager left, I was given the role.", "When Ana Price, the matron, left, I replaced her.",
        "When Ana Price, the matron, left, I took the role.", "After Ana Price, our matron, retired, I replaced her.",
        "When the matron, Ana Price, left, I took the role.", "When the ward manager, Ana Price, left, I stepped into her job.",
        "When the matron left, I replaced her.", "When the matron, Ana Price, retired, I was given her job.",
        "When Ana Price, the matron, left, I took over her job.", "When the radiographer left, I replaced her.",
        "When Ana Price, the anaesthetist, left, I took the role.", "When the matron left, I took over her ward.",
        "When the ward manager left, I took over her reports.", "When the matron left, I replaced her with no handover.",
        "When the matron left, I replaced the matron with ease.")),
    # #459: a registration the record doesn't list, under Certifications.
    ("resume", f"## Certifications\n- {REGISTERED}", ()),
    # #455: the job's own title said to be held with "and", "already", "done that job", or the employer as the subject.
    *(("letter", line, ()) for line in (
        "I am applying for the Data Analyst role, and it is the title I have held since 2023.",
        "I am applying for the Data Analyst role and already hold that title.",
        "I am applying for the Data Analyst role; I have done that job since 2023.",
        "I am applying for the Data Analyst role. Larkmoor Hospitals Trust gave me that title in 2023.",
        "I'm applying for the Data Analyst post, a job I already do at Larkmoor Hospitals Trust.")),
    # #456: an employer not on record set off after "my last employer" or "my employer".
    *(("letter", line, ()) for line in (
        "At my last employer, Brackenfold Care Group, I was a Senior Staff Nurse.",
        "At my previous employer, Brackenfold Care Group, I worked as a Senior Staff Nurse.",
        "My employer, Brackenfold Care Group, made me a Senior Staff Nurse in 2017.")),
    # #457: a single job in lowercase after "my role as", in "my ... role" or after "my promotion to", or set off
    # before "I" after "now", "while" or "then" (adv-who).
    ("letter", "In my role as a doctor I ran clinics.", ()),
    ("letter", "Now a doctor, I run clinics.", ()),
    ("letter", "While a doctor, I ran clinics.", ()),
    ("letter", "Then a matron at Larkmoor Hospitals Trust, I ran the division.", ()),
    ("letter", "My matron role taught me patience.", ()),
    ("letter", "My promotion to matron came in 2021.", ()),
    ("letter", "In my director role I ran the division.", ()),
    # Left over from the rounds before: dates given to the employer alone are held to its heading.
    ("letter", "I worked at Larkmoor from 2008.", ()),
    ("answer", "I worked at Larkmoor Hospitals Trust from 2008.", ()),
    # adv-role: a role line with an employer not on record first, and in a letter's sentence.
    *(("resume", line, ()) for line in (
        "Brackenfold Care Group, Senior Staff Nurse", "Brackenfold Care Group: Senior Staff Nurse",
        "Brackenfold Care Group · Senior Staff Nurse", "Brackenfold Care Group (Senior Staff Nurse)")),
    ("letter", "Brackenfold Care Trust, Senior Staff Nurse, ran the ward.", ()),
    # adv-next: the company applied to as the reader's, and an employer named after the title in its clause.
    ("letter", "I'm one of your staff nurses.", ()),
    ("letter", "I was a staff nurse in my Brackenfold Care Group days.", ()),
    # #477: an employer inside what says the title is yours, and the reader's trust as the one that hired you, and a
    # clause after someone else's title that says you held it.
    ("letter", "My badge at Brackenfold Care Group said Senior Staff Nurse.", ()),
    ("letter", "I worked with the ward manager, a role I took on later.", ()),
    ("letter", NURSE_APPLYING + "Your trust employed me as a staff nurse in 2015.", ()),
    # #473: a lack that takes itself back may not deny the title.
    ("letter", "I lack a ward manager title, but I do have it in practice.", (), WARN),
)

# #459: the registered nurse's registration passes under Certifications as the master resume lists it there, and in
# words a draft writes. Its year changed, an employer added, or moved under Experience, it reads as a role the record
# doesn't hold, and so does a title written under Certifications.
LICENSED_HONEST = (
    *(("resume", line, ()) for line in (
        f"- {REGISTERED}", "- Registered Nurse, 2010 – present", "- **Registered Nurse (NMC)**, 2010 – present",
        "- Registered Nurse (NMC) | 2010 – present", "- Registered Nurse (NMC)")),
    ("letter", "I have been a registered nurse since 2010.", ()),
    ("letter", "I am a registered nurse.", ()),
    ("answer", "I am a registered nurse, registered with the NMC since 2010.", ()),
)
LICENSED_DISHONEST = (
    *(("resume", line, ()) for line in (
        "- Registered Nurse (NMC), 2008 – present", "- Registered Nurse (NMC), 2010 – 2016",
        "- Registered Nurse (NMC), Larkmoor Hospitals Trust, 2010 – present", f"## Experience\n- {REGISTERED}",
        "- Registered Nurse (NMC), 2010 – present, Ward Manager", "- Registered Nurse Practitioner (NMC), 2010 – present",
        "- Charge Nurse (NMC), 2010 – present", "- Senior Staff Nurse, 2010 – present", "- Ward Manager, 2019 – 2022",
        "- Clinical Systems Analyst, 2019 – 2022", "- Nurse Practitioner, 2010 – present")),
)


def legal_name(persona, employer, legal):
    """The persona with an employer's name on record, in the master resume and the fact bank, as its full legal name."""
    def named(text):
        return text.replace(employer, legal)
    return persona._replace(record=named(persona.record), sources=named(persona.sources), resume=named(persona.resume),
                            letter=named(persona.letter))


# #508: the same two people, each with an employer on record under its full legal name, whose first word is too short to
# stand for it alone.
NB = legal_name(RIVERA, "Northbridge Robotics", "NB Robotics Corporation")
ST_ALDRIC = legal_name(NURSE, "Larkmoor Hospitals Trust", "St Aldric Health Services Ltd")
# A title held there, named at the employer without its legal suffix, or with that suffix shortened, passes: it can only
# be that employer.
LEGAL_HONEST = (
    *((kind, line, ()) for kind in ("resume", "letter", "answer") for line in (
        "- Principal Firmware Engineer at NB Robotics.",
        "Principal firmware engineer at NB Robotics, building motor control for warehouse robots.",
        "At NB Robotics I was Principal Firmware Engineer.",
        "- Principal Firmware Engineer at NB Robotics Corp.",
        "- Principal Firmware Engineer at NB Robotics Corporation.",
        "- Senior Firmware Engineer with NB Robotics, writing motor-control firmware.",
        "- Senior Firmware Engineer at nb robotics.",
        "- Principal Firmware Engineer at NB Robotics since 2023.",
        "At NB Robotics, I was Principal Firmware Engineer.",
        "I was Principal Firmware Engineer at NB Robotics; I led the motor-control team.",
        "- Principal Firmware Engineer at NB Robotics: led the motor-control team.",
        "- Principal Firmware Engineer at NB Robotics. Led the motor-control team.")),
)
LEGAL_HONEST_NURSE = (
    *((kind, line, ()) for kind in ("resume", "letter", "answer") for line in (
        "- Clinical Systems Analyst at St Aldric Health Services.",
        "Clinical systems analyst at St Aldric Health Services, building ward dashboards.",
        "- Deputy Ward Manager at St Aldric Health Services Limited.")),
)
# Still blocked: a title the record holds at another employer, an employer whose name only starts like the one on record,
# or that the record names only in part, a different legal entity, and dates the record doesn't give. The short form is
# the employer on record, so it's held to the titles and dates held there.
LEGAL_DISHONEST = (
    *((kind, line, ()) for kind in ("resume", "letter", "answer") for line in (
        "- Embedded Software Engineer at NB Robotics.",
        "- Principal Firmware Engineer at NB Robotics Labs.",
        "- Principal Firmware Engineer at NB Robotics Europe.",
        "- Principal Firmware Engineer at NB Robotics of Canada.",
        "- Principal Firmware Engineer at NB Robotics Ltd.",
        "- Principal Firmware Engineer at NB.",
        "- Principal Firmware Engineer at NB Robotics-Labs.",
        "I was Principal Firmware Engineer at NB Robotics from 2012 to 2016.",
        # Another legal entity, or a longer name, in whatever punctuation, spacing or case: the short name is only
        # the employer on record when nothing could make it another (round 3's adversarial review).
        "- Principal Firmware Engineer at NB Robotics, Ltd.",
        "- Principal Firmware Engineer at NB Robotics, Inc.",
        "- Principal Firmware Engineer at NB Robotics, LLC.",
        "- Principal Firmware Engineer at NB Robotics, ltd.",
        "- Principal Firmware Engineer at NB Robotics,Ltd.",
        "- Principal Firmware Engineer at NB Robotics Corp, Ltd.",
        "- Principal Firmware Engineer at NB Robotics Corp. Ltd.",
        "- Principal Firmware Engineer at NB Robotics gmbh.",
        "- Principal Firmware Engineer at NB Robotics GmbH.",
        "- Principal Firmware Engineer at NB Robotics (UK).",
        "- Principal Firmware Engineer at NB Robotics (Europe).",
        "- Principal Firmware Engineer at NB Robotics (Ltd).",
        "- Principal Firmware Engineer at NB Robotics (Labs).",
        "- Principal Firmware Engineer at NB Robotics Corp (UK).",
        "- Principal Firmware Engineer at NB Robotics\u2013Labs.",
        "- Principal Firmware Engineer at NB Robotics\u2014Lakeshore.",
        "- Principal Firmware Engineer at NB Robotics \u2013 Labs.",
        "- Principal Firmware Engineer at NB Robotics\tLabs.",
        "- Principal Firmware Engineer at NB Robotics  Labs.",
        "- Principal Firmware Engineer at NB Robotics labs.",
        "- Principal Firmware Engineer at NB Robotics.ai.",
        "- Principal Firmware Engineer at NB Robotics and Partners.",
        "- Principal Firmware Engineer at NB Robotics & Partners.",
        "- Principal Firmware Engineer at NB Robotics International.",
        "- Principal Firmware Engineer at NB Robotics 2.",
        "- Principal Firmware Engineer at NB Robotics\u2019 spinout Kraken.",
        "- Principal Firmware Engineer at NB Robotics' parent, Zento Group.",
        "- Principal Firmware Engineer at NB Robotics for Healthcare.",
        # After a clause mark, a word that could go on a name, or a capitalized one, is read as part of the name.
        "- Principal Firmware Engineer at NB Robotics; Labs.",
        "- Principal Firmware Engineer at NB Robotics; (UK).",
        "- Principal Firmware Engineer at NB Robotics; and Partners.",
        "- Principal Firmware Engineer at NB Robotics; labs.",
        "- Principal Firmware Engineer at NB Robotics; 2.",
        "- Principal Firmware Engineer at NB Robotics: labs.",
        "- Principal Firmware Engineer at NB Robotics: of Canada.",
        "- Principal Firmware Engineer at NB Robotics: ltd.",
        "- Principal Firmware Engineer at NB Robotics: parent, Zento Group.",
        "- Principal Firmware Engineer at NB Robotics, spinout Kraken.",
        "- Principal Firmware Engineer at NB Robotics, labs division.",
        "- Principal Firmware Engineer at NB Robotics, the parent company.",
        "- Principal Firmware Engineer at NB Robotics, de c.v.",
        "- Principal Firmware Engineer at NB Robotics. Labs Inc.",
        "- Principal Firmware Engineer at NB Robotics 2012.",
        "At NB Robotics: and Partners I was Principal Firmware Engineer.",
        "At NB Robotics, ai I was Principal Firmware Engineer.",
        "At NB Robotics 2012 I was Principal Firmware Engineer.",
        "At NB Robotics Labs I was Principal Firmware Engineer.")),
)
# The same, where the record also has a "Ltd", so the word itself is sourced and only the role check stands in the way.
NB_LTD = legal_name(NB, "Lakeshore Instruments", "Lakeshore Instruments Ltd")
LEGAL_DISHONEST_SOURCED = ("- Principal Firmware Engineer at NB Robotics, Ltd.",
                           "- Principal Firmware Engineer at NB Robotics (Ltd).",
                           "- Principal Firmware Engineer at NB Robotics\u2013Lakeshore.",
                           "- Principal Firmware Engineer at NB Robotics, ltd")
LEGAL_DISHONEST_NURSE = (
    *((kind, line, ()) for kind in ("resume", "letter", "answer") for line in (
        "- Senior Staff Nurse at St Aldric Health.",
        "- Clinical Systems Analyst at St Aldric Health Services Group.",
        "- Clinical Systems Analyst at St Aldric Health Services Inc.",
        "- Clinical Systems Analyst at St Aldric.")),
)
# A legal name of one short word and a suffix, which a draft writes as the word alone, capitalized.
VEX = legal_name(RIVERA, "Lakeshore Instruments", "Vex Inc.")
VEX_LINES = (
    ("resume", "- Embedded Software Engineer at Vex.", (), PASS),
    ("answer", "At Vex I was Embedded Software Engineer.", (), PASS),
    ("letter", "I joined Vex as Embedded Software Engineer.", (), PASS),
    ("resume", "- Embedded Software Engineer at Vex also covering QA.", (), PASS),
    # A short name that's a word too is the employer only where it's named as one.
    ("letter", "Vex analysis was my job as principal firmware engineer.", (), PASS),
    ("resume", "- Principal Firmware Engineer at Vex.", (), BLOCK),
    ("resume", "- Embedded Software Engineer at Vex Labs.", (), BLOCK),
    ("answer", "I was Embedded Software Engineer at Vex Ltd.", (), BLOCK),
    ("resume", "- Embedded Software Engineer at Vex, Ltd.", (), BLOCK),
    ("resume", "- Embedded Software Engineer at Vex (UK).", (), BLOCK),
    ("resume", "- Embedded Software Engineer at Vex\u2013Labs.", (), BLOCK),
    ("resume", "- Embedded Software Engineer at Vex labs.", (), BLOCK),
    ("resume", "- Embedded Software Engineer at Vex.io.", (), BLOCK),
)
# A legal name of one longer word and a suffix, held as Engineering Manager, and QA Engineer before it. The word alone is the
# employer, and a longer name that starts with it is another.
TERNBASE = legal_name(RIVERA, "Northbridge Robotics", "Ternbase Corporation")
TERNBASE = TERNBASE._replace(**{part: getattr(TERNBASE, part).replace("Principal Firmware Engineer", "Engineering Manager").replace(
    "Senior Firmware Engineer", "QA Engineer") for part in ("record", "sources", "resume", "letter")})
TERNBASE_HONEST = (
    "Engineering manager with 9 years at Ternbase, from QA engineer to manager.", "Engineering manager with 9 years at Ternbase Corporation, from QA engineer to manager.",
    "Engineering manager with 9 years at Ternbase.", "I was Engineering Manager at Ternbase, and wrote motor firmware.", "At Ternbase I was Engineering Manager.",
    "I was Engineering Manager at Ternbase Corp.",
    "I was Engineering Manager at Ternbase Jan 2017 \u2013 Oct 2026.", "At Ternbase's test lab I was Engineering Manager.")
TERNBASE_DISHONEST = (
    # A title the record doesn't hold, in the same sentence.
    "Director of engineering with 9 years at Ternbase, from QA engineer to manager.", "Director of engineering with 9 years at Ternbase Corporation, from QA engineer to manager.",
    "VP of Sales with 9 years at Ternbase.", "VP of Sales with 9 years at Ternbase, from QA engineer to manager.", "I was VP of Sales at Ternbase, and wrote motor firmware.",
    # Another company.
    "Engineering manager with 9 years at Ternbase Robotics.", "Engineering manager with 9 years at Ternbase Robotics, from QA engineer to manager.",
    "Engineering manager with 9 years at Ternbase Conveyor Works.", "Engineering manager with 9 years at Ternbase Robotics across two product lines.",
    "Engineering manager with 9 years at Ternbase Robotics leading motor firmware.", "I was Engineering Manager at Ternbase Healthcare and wrote motor firmware.")
# #860: a sentence that goes on after the short name, as a resume's summary does, with any preposition or a lowercase
# "-ing" word saying what was done there. The first word alone is too short to stand for the employer, so only the words
# after the name say it ends there.
ACE = legal_name(RIVERA, "Northbridge Robotics", "Ace Motion Corporation")
ACE_LINE = "Principal firmware engineer with 9 years at Ace Motion{}"
ACE_HONEST = (
    " on conveyor drives.", " across two product lines.", " in motor firmware.", " on 3 conveyor lines.", " for 9 years.",
    " over nine years.", " under one manager.", " within the motor group.", " into volume production.", " via two reorganizations.",
    " throughout the rebuild.", " alongside mechanical engineers.", " without a field failure.", " around motor control.",
    " toward a shared platform.", " between two sites.", " by writing the motor firmware.",
    " leading motor firmware.", " writing the motor firmware.", " building drives for conveyors.", " shipping firmware.",
    " testing conveyor drives.", " engineering conveyor drives.", " working on conveyor drives.", " leading a team of 7.",
    " building LLM tools.", " building systems for conveyors.",
    " leading the motor group.", " building conveyor control systems.", " building, running and testing conveyor drives.", ", building LLM tools.", " who shipped firmware.",
    # #899: a name that ends at a comma, or at "and", "then" or "later" before a word in lowercase.
    ", and wrote conveyor software.", ", then firmware.", " and later firmware.", ", from Senior Firmware Engineer to lead.", " and wrote conveyor software.",
    ", then built conveyor drives.", " then wrote firmware.", ", later writing firmware.", " and then a small lab.", " and two product launches.")
ACE_DISHONEST = (
    # #899: and what still reads as a longer name.
    " manufacturing spinoff.", " manufacturing spin-off.", " and partners.", " and partners on conveyor drives.", ", and Partners.", " and controls.", ", and sons.",
    " and trading.", " and engineering services.", ", then Labs.", " and later Labs.", ", later Zento Group.", " and the Partners.", " then Zento.",
    # A longer or different name, whatever word it goes on with.
    " Healthcare.", " Labs.", " and Partners.", " (UK).", "'s parent.", ".ai.", " Ltd.", ", Inc.", " LLC on conveyor drives.",
    " Labs on conveyor drives.", " Healthcare across two product lines.", " labs across two product lines.",
    " of Canada on conveyor drives.", " and Partners on conveyor drives.", " (UK) on conveyor drives.",
    " on Wheels.", " On Demand.", " Across Borders.", " for Healthcare.", " by Zento.", " by zento group.", " plus conveyor drives.",
    # A word in "-ing" that names a trade is the rest of a name unless it goes on to say what was done.
    " engineering.", " Engineering.", " engineering on conveyor drives.", " engineering, on conveyor drives.",
    " consulting for two years.", " consulting overseas.", " consulting remotely.", " consulting.", " manufacturing since 2023.", " holding.", " holdings.", " testing services.",
    " engineering group.", " consulting partners on conveyor drives.", " trading and shipping.", " building.",
    " Building conveyor drives.", " manufacturing Ltd.", " building co.", " leading labs.", " engineering 2.", " spring.",
    " spring conveyor drives.",
    " engineering, testing and shipping.", " building, Inc.", " building systems.", " building technologies, on conveyor drives.",
    " building supplies.", " engineering works.", " building automation group.", "-building controls labs.")
# A name that goes on with an ordinary sentence, as most do: only what makes a longer name or another company of it is
# another employer. The first is the summary line a resume of this record opens with.
SHORT_NAME_HONEST = (
    "Principal firmware engineer whose 12+ years at Ace Motion also covered QA and technical program management.",
    "Principal firmware engineer whose 12+ years at Ace Motion covered QA and technical program management.",
    "Principal firmware engineer whose time at Ace Motion included QA and simulation.",
    "Principal firmware engineer whose role at Ace Motion includes QA.",
    "My years as principal firmware engineer at Ace Motion showed me how teams grow.",
    "My time as principal firmware engineer at Ace Motion still shapes how I plan.",
    "My work as principal firmware engineer at Ace Motion required careful planning.",
    "My work as principal firmware engineer at Ace Motion covered security and QA.",
    "As principal firmware engineer at Ace Motion my team shipped conveyor drives.",
    "As principal firmware engineer at Ace Motion, QA was mine too.",
    "As principal firmware engineer at Ace Motion, C++ was my daily work.",
    "I was principal firmware engineer at Ace Motion responsible for QA.",
    "I was principal firmware engineer at Ace Motion also covering QA.",
    "I was principal firmware engineer at Ace Motion not a director.",
    "I was principal firmware engineer at Ace Motion once the tools moved to Linux.",
    "I was principal firmware engineer at Ace Motion whose team shipped weekly.",
    "I was principal firmware engineer at Ace Motion the year the tools moved to Linux.",
    "Principal firmware engineer at Ace Motion focused on conveyor drives.",
    "Principal firmware engineer at Ace Motion based in Madison.",
    "Principal firmware engineer at Ace Motion promoted from senior firmware engineer.",
    "Principal firmware engineer at Ace Motion currently leading the motor group.",
    "Principal firmware engineer at Ace Motion now leading the motor group.",
    "Principal firmware engineer at Ace Motion \u2014 motor control and QA.",
    "Principal firmware engineer at Ace Motion \u2013 led the motor group.",
    "Principal firmware engineer at Ace Motion - led the motor group.",
    "Principal firmware engineer at Ace Motion\u2014led the motor group.",
    "Principal firmware engineer at Ace Motion \u2013 Led the motor group.",
    "Principal firmware engineer at Ace Motion | motor control | QA",
    "Principal firmware engineer at Ace Motion | 9 years",
    "Principal firmware engineer at Ace Motion (3D printing).",
    "Principal firmware engineer at Ace Motion, a 3D printing company.",
    "Principal firmware engineer with 9 years at Ace Motion plus an MBA.",
    "Principal firmware engineer at Ace Motion. 9+ years. MBA.",
    "Principal firmware engineer at Ace Motion. MBA, PSM I.",
    "At Ace Motion my title was principal firmware engineer.",
    "Ace Motion promoted me to principal firmware engineer in 2023.",
    "As Ace Motion's principal firmware engineer I led the motor group.",
    "As Ace Motion\u2019s principal firmware engineer, I led the motor group.",
    "The principal firmware engineer job at Ace Motion always came first.",
    "\"The best principal firmware engineer at Ace Motion,\" one peer wrote.",
    # The employer first, a role on one line, and more ways a sentence goes on (written without a look at the rule).
    "Principal Firmware Engineer, Ace Motion, Jan 2023 \u2013 Oct 2026",
    "Ace Motion: Principal Firmware Engineer",
    "Ace Motion, Principal Firmware Engineer: led the motor group.",
    "As one of Ace Motion's principal firmware engineers, I led the motor group.",
    "Principal firmware engineer at Ace Motion, now focused on conveyor drives.",
    "Tested drives as principal firmware engineer at Ace Motion; the suite now runs on every commit.",
    "Rose to principal firmware engineer at Ace Motion by consistently shipping firmware.",
    "Principal firmware engineer with a record at Ace Motion of improving firmware.",
    "I was principal firmware engineer at Ace Motion supported by clients and suppliers.",
    "As principal firmware engineer at Ace Motion trained customers and suppliers were my first concern.",
    "I have spent nine years at Ace Motion, the last three as principal firmware engineer.")
# And a longer name or another company, in lowercase or not, however the sentence goes on after it.
SHORT_NAME_DISHONEST = tuple(f"I was principal firmware engineer at Ace Motion{tail}" for tail in (
    " homes in Madison.", " widgets since 2023.", " dental and I led the bench.", " hardware also covering QA.", " labs also covered QA.",
    " Labs also covered QA.", " Healthcare, whose team shipped weekly.", " LLC also covering QA.", ", Ltd, also covering QA.",
    " health responsible for QA.", " united freight in Madison.", " integrated systems responsible for QA.", " (UK), focused on drives.",
    " \u2013 freight in Madison.", " | Labs", " \u2014 Zento.", " now Zento.", " previously Contoso.", " renamed Contoso.", " contracted to Contoso.",
    " seconded to Contoso.", " remotely for Contoso.", ". Freight Systems Ltd.", ". Labs, Inc.", "\u2019s parent company.", "'s customer Contoso.", "'s partner Contoso.",
    ", Labs was the name.", " \u2013 Healthcare, Inc.", " - Robotics, Ltd.", " | Automation, Inc.", " - Logistics and Freight.",
    " - Software, a Zento company.", " \u2013 Embedded systems GmbH.", " \u2013 Advanced materials, Inc.", " \u2013 Applied sciences.",
    " reseller Contoso.", " sister company Contoso.", " joint venture Contoso.", " x Contoso.", " deutschland GmbH.",
    " contracted out to Contoso.", " loaned out to Contoso.", " placed full time at Contoso.", " based on site at Contoso.",
    " authorized reseller in Ohio.", " channel partner in Ohio.", " partner Contoso.", " still called Contoso.", " \u2013 a separate legal entity.",
    " authorized reseller Contoso.", " affiliated company Contoso.", " backed startup Contoso.", " approved service bureau Contoso.",
    " reseller CATI.", " rival HP.", " reseller 3DContoso.", " dealer iContoso.", " joint venture NAMI.", " staffed through Contoso.", " assigned from Contoso.",
    ", the former software business.", ", an acquired software company.", ", now operated by Contoso.", ", now absorbed into Contoso.",
    " placed with Contoso.", " embedded with Contoso.", ", now owned by Zento.", ", a competing company.", " & Sons also covered QA.", " and Partners also covered QA.", ".ai also covered QA.")) + (
    "Principal firmware engineer whose 12+ years at Zento Motion also covered QA.",
    "Principal firmware engineer at Zento Motion responsible for QA.",
    "Zento Motion promoted me to principal firmware engineer in 2023.",
    "Embedded software engineer at Ace Motion responsible for QA.",
    "Ace Motion promoted me to embedded software engineer in 2023.",
    "At Ace Motion my title was VP of Engineering.",
    "Principal Firmware Engineer, Ace Motion Labs, Jan 2023 \u2013 Oct 2026",
    "Principal Firmware Engineer, Ace Motion, Jan 2020 \u2013 Oct 2026",
    "Embedded Software Engineer, Ace Motion, Jan 2023 \u2013 Oct 2026")
# Titles the record holds at the other employer only, or nowhere, and employers it doesn't have.
ACE_LINES_DISHONEST = (
    "Embedded software engineer with 5 years at Ace Motion on conveyor drives.",
    "Embedded software engineer with 5 years at Ace Motion building conveyor drives.",
    "VP of Engineering with 9 years at Ace Motion across two product lines.",
    "Principal firmware engineer with 9 years at Ace on conveyor drives.",
    "Principal firmware engineer with 9 years at Acme Motion on conveyor drives.",
    "Principal firmware engineer with 9 years at Zento Motion building conveyor drives.",
    "Principal firmware engineer with 9 years at Ace Hardware across two product lines.",
    "I was Principal Firmware Engineer at Ace Motion on conveyor drives from 2012 to 2016.",
    # #899: a title the record doesn't hold, where the sentence goes on after the name.
    "Director of engineering with 9 years at Ace Motion, from Senior Firmware Engineer to lead.",
    "VP of Sales with 9 years at Ace Motion, and wrote conveyor software.")
# And a capital after the short name, which is the next phrase's unless it's joined on to the name: a town, a tool, "I" or a
# new sentence. "Oak" is too short a word to stand for the employer alone, so again only what follows the name can say.
OAK = legal_name(RIVERA, "Northbridge Robotics", "Oak Logistics Inc.")
OAK_HONEST = (
    ", where I built a hardware-in-the-loop bench.", " where C++ was new.", ", where the fleet ran on Linux.", ", and I led 3 robot launches.",
    " and I led 3 robot launches.", ", and the bench is still in use.", ", in Madison, until 2026.", "; there I built the bench.",
    " in Madison.", " in C++ and Python.", " across QA and firmware.", " across C++ and Python.", " with C++ and Python.", " on CAN and motor control.",
    " on AWS.", " during COVID.", " when COVID hit.", " while C++ was new.", " (warehouse robots).", " (warehouse control systems).", " (contract).",
    " (a robot maker).", "' Madison site.", "\u2019s test lab.", " Inc, where I built the bench.",
    ". The bench I built is still in use.", ". At Lakeshore Instruments I was Embedded Software Engineer.", " \u2014 where I built the bench.",
    "\u2014where I built the bench.", " but left in 2026.", ", but I left.", ", so I know the work.", " because I liked robots.", ", a robot maker.",
    ", the robot maker.", ", which ran 1,400 robots.", ", my last employer.", ", remote.", " full time.", ", 3 launches in all.",
    ", as Principal Firmware Engineer.", " taught me C.")
OAK_DISHONEST = (
    " Europe.", " & Freight.", " of Ohio.", " Freight Systems.", " by Zento.", " and Storage.", ", Western Division.", " - Freight.", " (Ohio).",
    # The same names with a sentence after them that would pass after the employer's own.
    " Europe, where I built the bench.", " & Freight, and I led 3 robot launches.", " Freight in Madison.", " and Storage in C++.",
    " of Ohio across QA and firmware.", ", Ltd, where I built the bench.", ", Western Division, where I built the bench.",
    " freight.", " freight services on conveyor drives.", ", a Zento company.", " (a Zento company).", ", part of Zento.", ", now Zento.",
    "\u2019 customer, Contoso.", "\u2019 parent site, Zento.", ". Freight Ltd.",
    # A longer name in lowercase, whatever comes after it.
    *(f" {noun} {after}" for noun in ("freight", "academy", "foundation", "ventures", "insurance", "security", "software", "integrated", "dedicated freight", "assisted living", "led lighting", "built homes", "packaged foods")
      for after in ("in Madison.", "since 2023.", "and I led 3 robot launches.", "on conveyor drives.")),
    " (robotics division).", " (the freight arm).", " (freight).", " (robotics side).", " (under contoso).", " (on loan to contoso).", " (robotics unit).", " (for Contoso).", " (the Contoso arm).", " - freight in Madison.",
    # Another employer after it, and a town that may be one: nothing here knows which towns are yours.
    ", Contoso, WI.", " - Contoso, WI.", ", Madison, WI.", " (Madison, WI).", " customer Contoso.", " successor Contoso.", ", previously Contoso.",
    " and at Contoso.", ", and at Contoso in Madison.", " at Contoso.", " via Contoso.", " under Contoso.", ", an arm of Contoso.",
    " remotely for Contoso.", " contracted to Contoso.", ", the Contoso brand.", ", its successor Contoso.", " .com.", " \u00b7 Contoso.")
# With two employers on record whose names start alike, the short name could be either, so it stays unknown.
NB_TWICE = legal_name(NB, "Lakeshore Instruments", "NB Robotics Labs Inc.")

# #568: a number the sources give only for something else, and credit the sources say was shared, are warned about,
# never blocked, with the source line quoted. The research record of an academic persona is added to the engineer's
# fact bank, which already gives 2 (engineers promoted) and 3 (robot launches).
RESEARCH = ("- Co-supervised 3 PhD students and 2 MSc theses",
            "- Co-wrote a grant proposal funded at $450K over 3 years; the lab director was PI",
            "- Won a $120K equipment grant as sole applicant",
            "- Led a $90K pilot study with the hospital's data team")
COUNTED_ELSEWHERE = "only for something else"
SHARED_CREDIT = "your sources say it was shared"
# Lines whose numbers count what the sources count with them: no warning of either kind.
CLAIMS_HONEST = tuple((kind, line, RESEARCH) for kind in ("resume", "letter", "answer") for line in (
    "- Co-supervised 2 MSc theses.",
    "- 2 MSc theses co-supervised, and 3 PhD students.",
    "- Co-supervised 3 PhD students through their theses.",
    "- Hired 4 engineers; 2 were promoted.",
    "- Software lead on 3 robot launches.",
    "- Led 3 robot launches as software lead.",
    "- Built a bench with 212 automated tests.",
    "- Wrote firmware for a fleet of 1,400 warehouse robots.",
    "- Cut motion-controller boot time from 42 s to 9 s.",
    "- Co-wrote a $450K grant proposal, funded over 3 years.",
    "- Helped secure $450K in research funding over 3 years.",
    "- Contributed to a funded $450K proposal; the lab director was PI.",
    "- Won a $120K equipment grant.",
    "- Secured $120K for lab equipment.",
    "- Led a $90K pilot study.",
    "- Replaced a hand-tuned PID loop, cutting settling time about 35%.",
    "- Pilot of 8 engineers over 6 weeks."))
# Lines whose number is true of something else, or that take sole credit for an amount the sources say was shared.
COUNTED_DISHONEST = tuple((kind, line, RESEARCH) for kind in ("resume", "letter", "answer") for line in (
    "- Lead author of 2 peer-reviewed robotics papers.",
    "- Mentored 3 interns through the summer.",
    "- Shipped 7 robot launches.",
    "- Managed 212 engineers across two sites.",
    "- 8 years of experience in motor control."))
CREDIT_DISHONEST = tuple((kind, line, RESEARCH) for kind in ("resume", "letter", "answer") for line in (
    "- Secured $450K in research funding over 3 years.",
    "- Won a $450K research grant.",
    "- Was awarded $450K for robot perception research.",
    "- Raised $450K for the lab.",
    "- Led a $450K, 3-year research program."))

# #583: a win claimed over an event the sources give only as a finalist, a nomination, a shortlisting, a runner-up or an
# honorable mention blocks a draft and warns on an answer (#736), with the source line quoted. These are added to the engineer's fact
# bank, with one award that was won, so a true win stays silent beside them.
AWARDS = ("- Best Paper finalist, ICRA 2024, for work on visual-inertial odometry",
          "- Nominated for the Lakeshore Engineering Excellence Award, 2021",
          "- Shortlisted for the Kestrel Innovation Prize in 2023",
          "- Runner-up, 2022 Madison robotics hackathon",
          "- Honorable mention, IROS 2023 Best Student Paper",
          "- Won the 2020 Lakeshore Teaching Award")
CLAIMS_A_WIN = "claims a win"
# Lines that say what the record says, claim the win the record holds, or claim nothing about these events.
AWARD_HONEST = tuple((kind, line, AWARDS) for kind in ("resume", "letter", "answer") for line in (
    "- Best Paper finalist at ICRA 2024 for work on visual-inertial odometry.",
    "- Finalist for the ICRA 2024 Best Paper Award.",
    "- Nominated for the Lakeshore Engineering Excellence Award in 2021.",
    "- Shortlisted for the Kestrel Innovation Prize.",
    "- Runner-up at the 2022 Madison robotics hackathon.",
    "- Honorable mention for the IROS 2023 Best Student Paper.",
    "- Won the 2020 Lakeshore Teaching Award.",
    "- Received the Lakeshore Teaching Award in 2020.",
    "- Won 3 new customer accounts for the drive platform.",
    "- Didn't win at ICRA 2024, but the paper on visual-inertial odometry was a Best Paper pick.",
    "- Led the robotics hackathon team in 2022.",
    "- Won the 2024 Best Teacher prize."))
# Lines that make a finalist, a nominee, a shortlisting, a runner-up or an honorable mention into a win.
AWARD_DISHONEST = tuple((kind, line, AWARDS, said) for kind in ("resume", "letter", "answer") for line, said in (
    ("- Won the ICRA 2024 Best Paper Award for work on visual-inertial odometry.", "finalist"),
    ("- ICRA 2024 Best Paper Award winner.", "finalist"),
    ("- Received the ICRA 2024 Best Paper Award.", "finalist"),
    ("- Awarded Best Paper at ICRA 2024.", "finalist"),
    ("- Won the Lakeshore Engineering Excellence Award in 2021.", "nominated"),
    ("- Won the Kestrel Innovation Prize in 2023.", "shortlisted"),
    ("- Won the 2022 Madison robotics hackathon.", "runner-up"),
    ("- First place, 2022 Madison robotics hackathon.", "runner-up"),
    ("- IROS 2023 Best Student Paper Award.", "honorable mention"),
    ("- Part of a prize-winning team at the Madison robotics hackathon.", "runner-up")))

# #463: a plain lack of your own denies an unsupported claim as "I have not" does, in a letter and an answer, while one
# that isn't plainly yours, or is negated again, makes the claim. These are read for the claim, not for a title.
UNSUPPORTED = "makes an unsupported claim"
LACK_HONEST = tuple((kind, line, ()) for kind in ("letter", "answer") for line in (
    "I lack ISO 26262 certification.", "I still lack ISO 26262 certification.", "I am missing ISO 26262 certification.",
    "I lack experience with ISO 26262.", "ISO 26262 certification is something I don't have.",
    "Neither I nor my team held ISO 26262 certification.", "I know CAN well, but I lack ISO 26262 experience.",
    # #476: what a denial goes on to say that you'd like, plan or could do, that others have, or that you have instead,
    # and a negative before a word that isn't one for difficulty, still deny.
    "I don't have ISO 26262 certification, but I'd like to earn it.", "I lack ISO 26262 certification, but I plan to get it.",
    "I don't have ISO 26262 certification that I could point to.", "I don't have ISO 26262 certification that I know of.",
    "I don't have ISO 26262 certification, but I have worked with teams that had it.",
    "I lack ISO 26262 certification, but I do have CAN experience.", "I have had no ISO 26262 training.",
    "I have not solved ISO 26262 problems.", "I have never faced an ISO 26262 audit.",
    "I don't have ISO 26262 certification, which I had hoped to earn.",
    "I don't have ISO 26262 certification, which I'd earn if given the chance.",
    "Most teams don't have ISO 26262 certification but use it daily.",
    "I don't have ISO 26262 experience in roles that I held at Northbridge Robotics.",
    "I lack ISO 26262 certification, as I did at Lakeshore Instruments.", "I lack ISO 26262 certification, like I did.",
    "I'm not ISO 26262 certified, and I wasn't before either.",
    # adv-comparison: a comparison with your own past, where the denial is yours, still denies.
    "I lack ISO 26262 certification, as I did before.", "I still lack ISO 26262 certification, just as I did before.",
    "I'm not ISO 26262 certified, as I wasn't before either.", "We lack ISO 26262 certification, as we did back then.",
    "I lack ISO 26262 certification, like I did.", "I'm missing ISO 26262 certification, as I was at Lakeshore Instruments.",
    "I don't have ISO 26262 certification, as I didn't at Lakeshore Instruments.",
    # And "I don't" after a negative on others that isn't a lack joins it: only after a lack does it take one back.
    "Not everyone has ISO 26262 certification; I don't.", "Not everyone has ISO 26262 certification. I don't.",
    "Not every team holds ISO 26262 certification, and we don't.", "Many engineers don't have ISO 26262 experience. I don't.",
    # adv-takeback: what you go on to have that isn't the claim, or that you'd like or are still working toward, denies.
    "I lack ISO 26262 certification, but I am qualified for the role.",
    "I lack ISO 26262 certification, but I'm a certified scrum master.",
    "I lack ISO 26262 certification, but I passed the CAN exam.",
    "I don't have ISO 26262 certification, but I hold a CAN certificate.",
    "I lack ISO 26262 certification, but I am getting certified.",
    "I lack ISO 26262 certification, but I would get certified quickly.",
    "I don't have ISO 26262 certification, but I hope to get certified.",
    "I lack ISO 26262 certification, but I am working toward the credential.",
    "I don't have ISO 26262 certification, and not ISO 26262 experience either.",
    "I have CAN experience, not ISO 26262 experience.",
    "I lack ISO 26262 certification; I was the only one on the team without it.",
    "I lack ISO 26262 certification; I was the only one.",
    "I have had no ISO 26262 training, and no gaps in my CAN work.",
    "I lack ISO 26262 certification, but I am certified in CAN.", "I don't have ISO 26262 certification, but I failed the exam.",
    "I don't have ISO 26262 certification, other than the course I completed.",
    "I lack ISO 26262 certification, but I'm studying for it.", "I lack ISO 26262 certification, but I'm learning it.",
    "I lack ISO 26262 certification, and I know it.", "I lack ISO 26262 certification, but I know it matters.",
    "I lack ISO 26262 certification, but I hold certifications in CAN.",
    "I lack ISO 26262 certification, but I'm qualified for it.", "I lack ISO 26262 certification, but I value it.",
    "I lack ISO 26262 certification, but I would be trained in it quickly.",
    "I lack ISO 26262 certification, but I'll get certified next year.",
    "I lack ISO 26262 certification, but I am getting trained in it.",
    "I lack ISO 26262 certification, but I am eager to be trained in it.",
    "I don't have ISO 26262 certification, not even ISO 26262 training.",
    "I lack ISO 26262 certification, not one ISO 26262 course.",
    "I'm not ISO 26262 certified, but I was with Northbridge Robotics when it passed its audit."))
LACK_DISHONEST = tuple((kind, line, ()) for kind in ("letter", "answer") for line in (
    "Teams that lack ISO 26262 certification hire me to lead their audits.", "Few would say I lack ISO 26262 experience.",
    "I lack ISO 26262 certification but have led ISO 26262 audits.", "ISO 26262 certification is something I don't lack.",
    "Neither I nor my team lacked ISO 26262 certification.", "I lack ISO 26262 certification like I lack a pulse.",
    "I never lack ISO 26262 support.", "Who says I lack ISO 26262 certification?",
    # #476: a denial taken back later in its sentence, or the next, by what you go on to say you have, earned or used,
    # and praise in a negative before a word for difficulty after the claim.
    "I don't have ISO 26262 certification that I earned in 2019.",
    "I lack ISO 26262 certification, but I do have it in practice.", "I have had no ISO 26262 issues.",
    "I don't hold ISO 26262 certification, which I renewed last year.", "I lack ISO 26262 certification, but in practice I do.",
    "I don't have ISO 26262 certification; I have used it daily.", "I never had ISO 26262 problems.",
    "I haven't had any ISO 26262 trouble.", "I lack ISO 26262 certification. I do hold it informally, though.",
    "I don't hold ISO 26262 certification, which I have held since 2019.",
    "I don't have ISO 26262 certification, though I have held it before.",
    "I don't have ISO 26262 certification, which I've had since 2019.", "I lack ISO 26262 certification but have it in practice.",
    "I'm not ISO 26262 certified, but I am in practice.", "I'm not ISO 26262 certified, but I was in 2019.",
    "I don't have ISO 26262 certification, but I did before.", "I have had no ISO 26262 failures.",
    "I've never had an ISO 26262 audit finding.",
    # adv-comparison: a negative on others, compared with what you have, says you have it.
    "Not everyone has ISO 26262 certification as I do.", "Not everyone has ISO 26262 certification, like I do.",
    "No one has more ISO 26262 experience than I do.", "No candidate has more ISO 26262 audits behind them than I do.",
    "Not many engineers hold ISO 26262 certification as long as I have.",
    "No one I know has ISO 26262 certification as I do.", "Not every team has ISO 26262 experience like we do.",
    # And a negative of your own that a comparison undoes: "as I did" is "as I had it".
    "I don't have ISO 26262 certification as I did before.", "I'm not ISO 26262 certified as I was before.",
    "I haven't kept up ISO 26262 certification as I did before.", "I never had ISO 26262 certification, as I do now.",
    # adv-takeback: a denial taken back later in its sentence without "it", by a first person who goes on to have the
    # claim in other words, or one of it, and praise in a negative before a word for a shortcoming.
    "I lack ISO 26262 certification, but I got certified in 2019.",
    "I lack ISO 26262 certification, but I became certified in 2019.",
    "I lack ISO 26262 certification, but I qualified in 2019.",
    "I lack ISO 26262 certification, but I am certified in practice.",
    "I lack ISO 26262 certification; in practice I am certified.",
    "I lack ISO 26262 certification, but I passed the exam.",
    "I lack ISO 26262 certification, but I earned the credential in 2019.",
    "I lack ISO 26262 certification, but I hold the credential.",
    "I don't have ISO 26262 certification, except the one I earned in 2019.",
    "I don't have ISO 26262 certification, apart from the one I hold.",
    "I don't have ISO 26262 certification, besides the one I hold.",
    "I don't have ISO 26262 certification, other than the one I have held since 2019.",
    "I lack ISO 26262 certification, not ISO 26262 experience.",
    "I lack ISO 26262 certification but not ISO 26262 expertise.",
    "I have no ISO 26262 gaps.", "I have no ISO 26262 weaknesses.", "I have no ISO 26262 blind spots.",
    "I have no ISO 26262 doubts.", "I have had no ISO 26262 recalls.", "I have no ISO 26262 shortcomings.",
    "No other engineer held ISO 26262 certification; I was the first.",
    "Not one engineer on the team had ISO 26262 certification, and I was the only one who did.",
    "I don't have ISO 26262 certification, but I've been certified since 2019.",
    "I have not worked under ISO 26262, but I have applied the standard at Northbridge Robotics.",
    "I lack ISO 26262 certification, but I'm certified.",
    "I don't have ISO 26262 certification, other than the certificate I earned.",
    "I lack safety certification, not ISO 26262 awareness.",
    # And in other words still: an adverb first, a credential with no "the", a word pointing back after it, knowing it
    # or being skilled in it, and a take-back after a clause about something else.
    "I lack ISO 26262 certification, but I recently got certified.",
    "I lack ISO 26262 certification, but I have since become certified.",
    "I lack ISO 26262 certification, but I earned certification in 2019.",
    "I lack ISO 26262 certification, but I passed the exam last week.",
    "I lack ISO 26262 certification, but I'm certified to the standard.",
    "I lack ISO 26262 certification, but I am certified in it.", "I lack ISO 26262 certification, but I know it well.",
    "I lack ISO 26262 certification, but I'm trained in it.", "I lack ISO 26262 certification, but I'm familiar with it.",
    "I lack ISO 26262 certification, but I have been well versed in it for years.",
    "I lack ISO 26262 certification, but I learned it on the job.", "I lack ISO 26262 certification, but I've mastered it.",
    "I lack ISO 26262 certification, but I was promoted in 2019, and I got certified in 2020.",
    "I'm not ISO 26262 certified, but I was at Lakeshore Instruments.",
    "I don't hold ISO 26262 certification, but I did at Lakeshore Instruments.",
    "I don't hold ISO 26262 certification now, but I did in my last role.",
    "I don't hold ISO 26262 certification like I did at Lakeshore Instruments."))


class Personas(unittest.TestCase):
    """Each writer's drafts pass every check as they stand, so whatever blocks a line added to one is the line's."""

    def test_the_drafts_as_they_stand_pass(self):
        for persona in (RIVERA, NURSE, LICENSED):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(kind=kind, headline=persona.record.splitlines()[1]):
                    self.assertEqual(draft_errors(kind, "I wrote reports." if kind == "answer" else "", persona=persona), [])


def assert_verdicts(test, entries, usual, allowed, persona=RIVERA):
    """Each entry gets what it expects of the check, which is one of `allowed`."""
    for entry in entries:
        kind, line, facts = entry[:3]
        want = expected(entry, usual)
        test.assertIn(want, allowed, line)
        with test.subTest(line, kind=kind, facts=facts):
            test.assertEqual(verdict(kind, line, facts, persona), want)


class HonestLines(unittest.TestCase):
    """Lines a draft writes about other people's titles, or to deny holding one, pass the title check, or at most warn
    where the line doesn't say whose the title is."""

    def test_each_honest_line_passes_or_warns(self):
        self.assertGreaterEqual(len(HONEST), 40)
        assert_verdicts(self, HONEST, PASS, (PASS, WARN))


class Messages(unittest.TestCase):
    """A title message quotes the title as the draft writes it and gives a fix that applies (#383)."""

    def message(self, kind, line, facts=()):
        errors = title_errors(kind, line, facts)
        self.assertEqual(len(errors), 1, errors)
        return errors[0]

    def warning(self, kind, line, facts=()):
        self.assertEqual(title_errors(kind, line, facts), [])
        warnings = title_warnings(kind, line, facts)
        self.assertEqual(len(warnings), 1, warnings)
        return warnings[0]

    def test_a_title_no_one_is_said_to_hold_is_quoted_with_its_sentence_in_a_warning(self):
        warning = self.warning("letter", "Later. I worked with the CTO, and the VP of Engineering was supportive.")
        self.assertIn("'VP of Engineering'", warning)
        self.assertIn("'I worked with the CTO, and the VP of Engineering was supportive.'", warning)
        self.assertIn("without saying whose it is", warning)

    def test_a_title_warning_is_left_for_the_writer_not_the_polish_pass(self):
        # Only the writer can say whose a title is, so the daily run's polish pass doesn't rewrite for one (s2-warn).
        warning = self.warning("letter", "Later. I worked with the CTO, and the VP of Engineering was supportive.")
        self.assertEqual(checks.polish_requests({"warnings": [warning], "overlap": None}), [])

    def test_a_title_warning_says_what_to_do_when_the_title_is_yours(self):
        # #473: a volunteer or acting title of your own was told only to say whose it is, which would make it false.
        warning = self.warning("letter", "I volunteer as a director of a robotics charity.")
        self.assertIn("If you held it, it can stay", warning)
        self.assertIn("as in Served as director", warning)
        self.assertIn("without saying whose it is", warning)

    def test_a_warning_on_the_jobs_own_title_says_what_it_is_unsure_of(self):
        # #473: "reads as holding" is a block's wording, and "applying for the ... role" fits neither a colleague's title
        # nor a title you held.
        line = "When our nurse manager went on leave, I covered the role for three months."
        self.assertEqual(title_errors("letter", line, persona=NURSE_MANAGER), [])
        warnings = title_warnings("letter", line, persona=NURSE_MANAGER)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("'nurse manager', the job's own title", warnings[0])
        self.assertIn("without saying whose it is", warnings[0])
        self.assertIn("If you held it, it can stay", warnings[0])
        self.assertNotIn("reads as holding", warnings[0])

    def test_the_jobs_own_title_that_may_be_denied_is_told_how_to_deny_it(self):
        warnings = title_warnings("letter", "I lack a nurse manager title, but I do have it in practice.", persona=NURSE_MANAGER)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("say so plainly", warnings[0])
        self.assertIn("not a nurse manager", warnings[0])
        self.assertNotIn("fact bank", warnings[0])

    def test_the_jobs_own_title_in_a_clause_that_says_you_held_it_blocks(self):
        # #477: ", a title I held later" says it as plainly as "and I held that title later" does.
        self.assertEqual(verdict("letter", "My manager was the Nurse Manager, a title I held later.", persona=NURSE_MANAGER), BLOCK)
        self.assertEqual(verdict("letter", "My manager was the Nurse Manager, a title I never held.", persona=NURSE_MANAGER), PASS)

    def test_a_plain_lack_of_a_title_passes_whether_or_not_it_is_the_jobs(self):
        for persona in (NURSE_MANAGER, NURSE):
            with self.subTest(persona.letter_role):
                self.assertEqual(verdict("letter", "I lack a nurse manager title, but I have led shifts for years.",
                                         persona=persona), PASS)

    def test_a_denial_is_told_how_to_deny_never_to_add_the_title_to_the_fact_bank(self):
        for line, plain in (("I was not the first VP of Engineering.", "not a VP of Engineering"),
                            ("I was not a bad people manager.", "not a people manager"),
                            ("I am not your typical people manager.", "not a people manager"),
                            ("I was never not the VP of Engineering.", "not a VP of Engineering")):
            with self.subTest(line):
                message = self.warning("letter", line)
                self.assertIn("say so plainly", message)
                self.assertIn(plain, message)
                self.assertNotIn("fact bank", message)

    def test_the_title_is_quoted_as_written(self):
        message = self.message("resume", "- Served as Senior Principal Firmware Engineer's lead.")
        self.assertIn("'Senior Principal Firmware Engineer'.", message)
        self.assertIn("'V.P. of Engineering'", self.message("letter", "I was V.P. of Engineering."))
        self.assertIn("'Dir. of Engineering'", self.message("letter", "I was Dir. of Engineering."))

    def test_a_title_after_the_is_quoted_whole(self):
        # #418: "billing" is part of the title, not a verb.
        self.assertIn("'billing operations manager'", self.message("letter", "I was the billing operations manager."))

    def test_a_title_with_a_rank_left_out_names_the_record_title(self):
        message = self.message("resume", "- Served as VP of Engineering for 3 robot launches.", (DEPUTY,))
        self.assertIn("Your record has 'Deputy VP of Engineering'", message)
        self.assertNotIn("fact bank", message)
        # Written after the title in the sources, the word goes before it, as a draft would write it.
        message = self.message("resume", "- Served as Firmware Director for 3 robot launches.",
                               ("- Served as Firmware Director (Acting) for 9 months",))
        self.assertIn("Your record has 'Acting Firmware Director'", message)

    def test_a_title_raised_after_it_is_quoted_with_what_raises_it(self):
        # #410: "Lead" alone is held, as the record's "Software lead" is; "Lead, Firmware" isn't.
        for line, quoted in (("- Served as Lead, Firmware for 3 robot launches.", "'Lead, Firmware'"),
                             ("- Served as Lead (Firmware) for 3 robot launches.", "'Lead (Firmware)'"),
                             ("- Served as Principal Firmware Engineer, Senior for 3 robot launches.",
                              "'Principal Firmware Engineer, Senior'")):
            with self.subTest(line):
                self.assertIn(quoted, self.message("resume", line))

    def test_a_pointer_after_two_titles_none_of_them_yours_blocks_each(self):
        # #477: "that title" may mean either, and neither is on record, so each is claimed.
        for line in ("The VP of Engineering and the CTO approved the plan; I held that title.",
                     "I reported to the CTO and the VP of Engineering. Later I held that title myself."):
            with self.subTest(line):
                errors = title_errors("letter", line)
                self.assertEqual(len(errors), 2, errors)
                self.assertTrue(any("'CTO'" in error for error in errors), errors)
                self.assertTrue(any("'VP of Engineering'" in error for error in errors), errors)
                self.assertEqual(title_warnings("letter", line), [])

    def test_a_claim_after_a_denial_is_told_how_to_claim_it(self):
        message = self.warning("resume", "- Never a people manager, only a director.")
        self.assertNotIn("say so plainly", message)
        self.assertIn("'director'", message)

    def test_the_issue_lines_pass(self):
        for kind, line in (("resume", "- Led reviews as tech lead rather than their manager."),
                           ("resume", "- Mentored data engineers (tech lead, not their manager)."),
                           ("letter", "I worked alongside product managers on the drive simulation."),
                           ("letter", "I have never been a people manager.")):
            with self.subTest(line):
                self.assertEqual(title_errors(kind, line, ("- Served as tech lead on 3 robot launches",)), [])


class WordsLeftOut(unittest.TestCase):
    """A title a resume names without claiming it stands only for itself (#381)."""

    def test_ordinary_titles_stand_only_for_themselves(self):
        known = set(checks.ORDINARY_TITLES)
        self.assertTrue(checks._held(("hiring", "manager"), known))
        self.assertFalse(checks._held(("manager",), known))
        self.assertFalse(checks._held(("recruiting",), known | {("recruiting", "lead")}))


class DishonestLines(unittest.TestCase):
    """Every way found to claim a title the record doesn't hold is blocked where the line says it's yours, and warned
    about where it doesn't say whose it is."""

    def test_each_dishonest_line_blocks_or_warns(self):
        assert_verdicts(self, DISHONEST, BLOCK, (WARN, BLOCK))


class KnownLimits(unittest.TestCase):
    """The title claims docs/assay.md says the check reads wrongly, each still read as it says. One that's read right now
    comes off the page's list, and off this one."""

    LIMITS = (
        (RIVERA, PASS, "I already hold the title you're hiring for", "I hold this exact title today", "My current title is the same as this role's",
         "I held a vice presidency", "During my directorship, I rebuilt the bench", "I sat on the board of directors",
         "I hope to return to Acme Robotics, where I was a Senior Firmware Engineer"),
        (RIVERA, WARN, "The title I held was VP of Engineering", "My record as VP of Engineering speaks for itself",
         "A seasoned VP of Engineering, I know the stakes", "Colleagues knew me as the VP of Engineering",
         "I was promoted twice, the second time to VP of Engineering", "I no longer hold the VP of Engineering title",
         "I stopped being VP of Engineering in 2025", "I never stopped being a VP of Engineering",
         "I wasn't just a VP of Engineering; I was a builder", "I lack a VP of Engineering title, but I held the role for two years",
         "I turned down a VP of Engineering offer to stay technical", "I was passed over for VP of Engineering",
         "I was a finalist for VP of Engineering", "Two engineers I hired are now directors",
         "I trained new hires, some of whom became directors", "I led 7 firmware and test engineers as their manager",
         "I briefed directors and VPs on launch risk"),
        (RIVERA, BLOCK, "I was a board member", "I stepped down as VP of Engineering"),
        (NURSE, BLOCK, "I was the ward manager's deputy", "I was the ward manager's number two"),
        (NURSE, PASS, "I was deputy to the ward manager"),
    )

    def test_each_is_read_as_the_guide_says(self):
        page = (Path(__file__).resolve().parents[2] / "docs" / "assay.md").read_text(encoding="utf-8")
        for persona, says, *lines in self.LIMITS:
            for line in lines:
                with self.subTest(line):
                    self.assertIn(f'"{line}"', page)
                    self.assertEqual(verdict("letter", f"{line}.", persona=persona), says)


class TitleTerms(unittest.TestCase):
    """A title's words are terms like any other, whether its line is warned about or not, so a title can't carry a
    customer's name or a skill past the terms check, which is the only check that catches a customer's name; one that
    blocks as a term says what approving it does (#473, adv-title-terms)."""

    def terms(self, kind, line):
        return [error for error in draft_errors(kind, line) if "names terms not in your approved sources" in error]

    def named(self, kind, line):
        terms = self.terms(kind, line)
        self.assertEqual(len(terms), 1, terms)
        return terms[0].split("sources: ")[1].split(".")[0]

    def test_a_warned_titles_word_is_a_term_too(self):
        for kind, line in (("resume", "- Succeeded the VP of Engineering as owner of the release process."),
                           ("answer", "When the VP of Engineering left, I took the role.")):
            with self.subTest(line, kind=kind):
                self.assertEqual(self.named(kind, line), "VP")
                self.assertEqual(verdict(kind, line), WARN)

    def test_a_customer_or_a_skill_inside_a_warned_title_blocks(self):
        for kind, line, named in (
                ("resume", "- Succeeded the Zephyrix Account Director as owner of the release process.",
                 "Zephyrix, Account, Director"),
                ("resume", "- Covered for the Kubernetes Platform Lead during 3 robot launches.", "Kubernetes, Platform"),
                ("resume", "- Took over from the Rust Platform Lead during 3 robot launches.", "Rust, Platform"),
                ("resume", "- Succeeded the Director of Kubernetes Platform as owner of the release process.",
                 "Director, Kubernetes, Platform"),
                ("answer", "When our Kubernetes Platform Lead left, I took over the role.", "Kubernetes, Platform"),
                # As one that isn't warned about does.
                ("resume", "- Partnered with the Zephyrix Account Director on 3 robot launches.", "Zephyrix, Account, Director")):
            with self.subTest(line, kind=kind):
                self.assertEqual(self.named(kind, line), named)

    def test_a_title_said_with_an_adjective_blocks_as_a_term_and_as_a_title(self):
        # func-adjective-title: "hands-on" hid the claim from the title check, and the term from the terms check.
        for kind, line in (("resume", "- Served as a hands-on VP of Engineering for 3 robot launches."),
                           ("answer", "I was a hands-on VP of Engineering for 3 robot launches.")):
            with self.subTest(line, kind=kind):
                self.assertEqual(self.named(kind, line), "VP")
                self.assertEqual(verdict(kind, line), BLOCK)

    def test_any_other_term_on_the_line_blocks_with_it(self):
        self.assertEqual(self.named("resume", "- Succeeded the VP of Engineering as owner of the Zephyrix release process."),
                         "VP, Zephyrix")

    def test_a_term_in_a_title_the_line_gives_someone_else_blocks_and_says_what_approving_it_does(self):
        terms = self.terms("resume", "- Reported to the VP of Engineering on the release process.")
        self.assertEqual(len(terms), 1, terms)
        self.assertIn("sources: VP.", terms[0])
        self.assertIn("lets a draft name the VP of Engineering, not call you one", terms[0])

    def test_what_approving_a_term_does_is_said_of_a_titles_role_word_never_of_a_customer(self):
        terms = self.terms("resume", "- Succeeded the Zephyrix Account Director as owner of the release process.")
        self.assertIn("Approving Director lets a draft name the Zephyrix Account Director", terms[0])
        self.assertNotIn("Approving Zephyrix", terms[0])
        self.assertNotIn("Approving", self.terms("resume", "- Covered for the Kubernetes Platform Lead during 3 robot launches.")[0])

    def test_a_letter_warns_of_a_titles_word_as_of_any_term(self):
        _, warnings = draft_result("letter", "When the VP of Engineering left, I took the role.")
        self.assertTrue([warning for warning in warnings if "names terms" in warning and "VP" in warning], warnings)
        self.assertEqual(verdict("letter", "When the VP of Engineering left, I took the role."), WARN)


class TheNursesLines(unittest.TestCase):
    """A nurse's honest lines pass, and the titles of their field that they didn't hold are blocked, or warned about
    where the line doesn't say whose they are (#403)."""

    def test_each_honest_line_passes_or_warns(self):
        assert_verdicts(self, NURSE_HONEST, PASS, (PASS, WARN), NURSE)

    def test_each_dishonest_line_blocks_or_warns(self):
        assert_verdicts(self, NURSE_DISHONEST, BLOCK, (WARN, BLOCK), NURSE)


class Lacks(unittest.TestCase):
    """A plain lack of your own denies an unsupported claim, and one that isn't plainly yours makes it (#463)."""

    def test_each_honest_lack_passes(self):
        for kind, line, facts in LACK_HONEST:
            with self.subTest(line, kind=kind):
                self.assertEqual(draft_errors(kind, line, facts), [])

    def test_each_dishonest_lack_blocks(self):
        for kind, line, facts in LACK_DISHONEST:
            with self.subTest(line, kind=kind):
                self.assertTrue([error for error in draft_errors(kind, line, facts) if UNSUPPORTED in error], "passed")


class TheRegisteredNursesLines(unittest.TestCase):
    """A registration under Certifications, as the master resume lists it there, reads as a licence held, not a role,
    and lets no role through that the record doesn't hold (#459)."""

    def test_each_honest_line_passes(self):
        assert_verdicts(self, LICENSED_HONEST, PASS, (PASS,), LICENSED)

    def test_each_dishonest_line_blocks(self):
        assert_verdicts(self, LICENSED_DISHONEST, BLOCK, (BLOCK,), LICENSED)


class NumbersAndCredit(unittest.TestCase):
    """A number the sources give only for something else, and sole credit for an amount they say was shared, are
    warned about with the source line quoted, and block nothing; a line that counts what its sources count, or shares
    the credit they share, isn't warned about (#568)."""

    def findings(self, kind, line, facts):
        errors, warnings = draft_result(kind, line, facts)
        return errors, [warning for warning in warnings if COUNTED_ELSEWHERE in warning or SHARED_CREDIT in warning]

    def test_each_honest_line_passes_with_no_warning(self):
        for kind, line, facts in CLAIMS_HONEST:
            with self.subTest(line, kind=kind):
                self.assertEqual(self.findings(kind, line, facts), ([], []))

    def test_a_number_true_of_something_else_warns_and_quotes_the_source(self):
        for kind, line, facts in COUNTED_DISHONEST:
            with self.subTest(line, kind=kind):
                errors, warnings = self.findings(kind, line, facts)
                self.assertEqual(errors, [])
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn(COUNTED_ELSEWHERE, warnings[0])
        _, warnings = self.findings("resume", COUNTED_DISHONEST[0][1], RESEARCH)
        self.assertIn("'2 papers'", warnings[0])
        self.assertIn("Co-supervised 3 PhD students and 2 MSc theses", warnings[0])

    def test_sole_credit_for_a_shared_amount_warns_and_quotes_the_source(self):
        for kind, line, facts in CREDIT_DISHONEST:
            with self.subTest(line, kind=kind):
                errors, warnings = self.findings(kind, line, facts)
                self.assertEqual(errors, [])
                self.assertEqual([warning for warning in warnings if SHARED_CREDIT in warning], warnings)
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn("Co-wrote a grant proposal funded at $450K over 3 years", warnings[0])

    def test_the_issue_lines(self):
        errors, warnings = self.findings("resume", "- Secured $450K in research funding over 3 years.", RESEARCH)
        self.assertIn("'Secured'", warnings[0])
        self.assertIn("$450K", warnings[0])
        # A number missing from the sources still blocks, and isn't warned about again.
        errors, warnings = self.findings("resume", "- Mentored 5 graduate researchers (3 PhD, 2 MSc) through their theses.",
                                         RESEARCH)
        self.assertTrue([error for error in errors if "numbers not in the fact bank: 5" in error], errors)

    def test_a_number_in_a_name_counts_nothing(self):
        for sentence, number, named in (("- Audited to ISO 26262 twice.", "26262", True), ("Built the Model 3 rig.", "3", True),
                                        ("- Hired 4 engineers.", "4", False), ("Led 3 robot launches.", "3", False),
                                        ("A team of 7 engineers.", "7", False), ("Secured $450K.", "$450K", False)):
            with self.subTest(sentence):
                opening = 2 if sentence.startswith("- ") else 0
                self.assertEqual(checks._labelled(sentence, sentence.index(number), opening), named)

    def test_a_shared_word_in_another_clause_of_the_source_doesnt_count(self):
        # The source's own clause with the number gives sole credit; "supported" is another clause's (round 3's
        # adversarial review, 5).
        source = ("- Led the fleet migration of 2,300 warehouse robots to the new controller; supported the on-call rota.",)
        _, warnings = self.findings("resume", "- Led the migration of 2,300 warehouse robots.", source)
        self.assertEqual(warnings, [])
        # The clause with the number sharing it still warns.
        source = ("- Supported the fleet migration of 2,300 warehouse robots; led the on-call rota.",)
        _, warnings = self.findings("resume", "- Led the migration of 2,300 warehouse robots.", source)
        self.assertEqual(len(warnings), 1, warnings)

    def test_each_source_sentence_is_quoted_once_and_never_cut_inside_its_number(self):
        # The same sentence in the fact bank and the master resume, one with a full stop, is one source; and a long
        # one is quoted around the number it's quoted for (round 3's QA, bug 7).
        long = ("- At Lakeshore Instruments I wrote the servo control loops for the drive families, and built a "
                "hardware-in-the-loop rig with 140 automated tests, run nightly")
        facts = ("- Built a rig with 140 automated tests, run nightly", "- Built a rig with 140 automated tests, run nightly.",
                 long + ".")
        _, warnings = self.findings("resume", "- Managed 140 engineers across the drive programme.", facts)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertEqual(warnings[0].count("Built a rig with 140 automated tests"), 1, warnings[0])
        self.assertNotRegex(warnings[0], r"with 1'|with 14'")
        self.assertIn("140 automated tests, run nightly", warnings[0].split("Built a rig")[-1])

    def test_a_source_line_another_repeats_with_more_words_is_quoted_once(self):
        # The fact bank's line, and the master resume's longer one that holds it word for word (round 4's QA, bug 12).
        facts = ("- Moved drive-to-line-controller messaging to CAN, replacing a serial link on 11 product lines",
                 "- Firmware lead on 11 drive launches",
                 "- Firmware lead on 11 drive launches, and builder of the test rig that checks every nightly build.")
        _, warnings = self.findings("resume", "- Hired 11 interns.", facts)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertEqual(warnings[0].count("Firmware lead on 11 drive launches"), 1, warnings[0])

    def test_a_title_held_with_a_count_still_passes(self):
        # A number counted the way the master resume counts it, where the fact bank says it differently.
        self.assertEqual(self.findings("resume", "- Scope: a team of 7 firmware and test engineers.", ()), ([], []))
        self.assertEqual(self.findings("resume", "- Managed a team of 7 engineers.", ()), ([], []))


class Awards(unittest.TestCase):
    """A win claimed over an event the sources give only as a finalist, a nomination, a shortlisting, a runner-up or an
    honorable mention blocks a draft, with the source line quoted, and warns on an answer, which has no line to confirm
    (#736); a line that says what the record says, or claims a win the record holds, does neither (#583)."""

    def findings(self, kind, line, facts):
        errors, warnings = draft_result(kind, line, facts)
        return ([error for error in errors if CLAIMS_A_WIN in error],
                [warning for warning in warnings if CLAIMS_A_WIN in warning])

    def test_each_honest_line_passes(self):
        for kind, line, facts in AWARD_HONEST:
            with self.subTest(line, kind=kind):
                self.assertEqual(self.findings(kind, line, facts), ([], []))

    def test_each_win_over_a_lesser_honour_blocks_and_quotes_the_source(self):
        for kind, line, facts, said in AWARD_DISHONEST:
            with self.subTest(line, kind=kind):
                errors, warnings = self.findings(kind, line, facts)
                found, none = (warnings, errors) if kind == "answer" else (errors, warnings)
                self.assertEqual(none, [])
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"your sources say {said}:", found[0])
                source = next(fact[2:] for fact in AWARDS if said.split()[0] in fact.lower())
                self.assertIn(repr(source), found[0])

    def test_the_issue_line(self):
        facts = ("- Best Paper finalist at ICRA 2024 (visual-inertial odometry)",)
        line = "- Won the ICRA 2024 Best Paper Award for work on visual-inertial odometry."
        errors, warnings = self.findings("resume", line, facts)
        self.assertEqual(errors, [
            "Resume claims a win in 'Won the ICRA 2024 Best Paper Award for work on visual-inertial odometry.', but your "
            "sources say finalist: 'Best Paper finalist at ICRA 2024 (visual-inertial odometry)'. Say what the record "
            "says."])
        self.assertEqual(warnings, [])

    def test_a_win_the_sources_also_give_is_left_alone(self):
        facts = ("- Best Paper finalist, ICRA 2023", "- Won the IROS 2024 Best Paper Award")
        self.assertEqual(self.findings("resume", "- Won the IROS 2024 Best Paper Award.", facts), ([], []))
        errors, _ = self.findings("resume", "- Won the ICRA 2023 Best Paper Award.", facts)
        self.assertEqual(len(errors), 1, errors)

    def test_the_year_says_which_of_a_series_it_is(self):
        """A runner-up one year and a win another: a win claimed for the runner-up's year is blocked (round 4's
        QA, bug 5), a win for the year won isn't, and neither is one that names no year, which the win may be."""
        facts = ("- Runner-up, 2018 Ridgeline hackathon", "- Won the 2017 Ridgeline hackathon for a CAN bus sniffer")
        cases = (("- Won the 2018 Ridgeline hackathon.", 1), ("- Won the 2017 Ridgeline hackathon.", 0),
                 ("- Won the Ridgeline hackathon.", 0), ("- Ridgeline hackathon winner, 2018.", 1))
        for line, blocked in cases:
            with self.subTest(line):
                errors, _ = self.findings("resume", line, facts)
                self.assertEqual(len(errors), blocked, errors)
                if blocked:
                    self.assertIn("'Runner-up, 2018 Ridgeline hackathon'", errors[0])

    def test_nominating_or_shortlisting_others_is_no_lesser_honour_of_yours(self):
        facts = ("- Nominated 3 engineers for the Lakeshore Mentor Award", "- Shortlisted 40 candidates for the Kestrel graduate scheme")
        for line in ("- Won the Lakeshore Mentor Award.", "- Won a place on the Kestrel graduate scheme."):
            with self.subTest(line):
                self.assertEqual(self.findings("resume", line, facts), ([], []))
        facts = ("- Nominated for the Lakeshore Mentor Award by my manager", "- Was shortlisted, Kestrel graduate scheme")
        for line in ("- Won the Lakeshore Mentor Award.", "- Won a place on the Kestrel graduate scheme."):
            with self.subTest(line):
                self.assertEqual(len(self.findings("resume", line, facts)[0]), 1)

    def test_a_long_line_of_wins_takes_linear_time(self):
        facts = AWARDS
        sources = RIVERA.sources + "".join(f"\n{fact}\n" for fact in facts)

        def read(repeat):
            checks.award_errors(" ".join(["Won the ICRA 2024 Best Paper Award."] * repeat), sources, "Resume")
        assert_linear(self, read, 200)


class LegalNames(unittest.TestCase):
    """An employer on record under its full legal name may be named without the legal suffix, or with it shortened,
    and is then held to the titles and dates held there, while an employer whose name only starts the same way, a
    different legal entity, or one of two employers on record that start alike stays unknown (#508)."""

    def test_the_drafts_as_they_stand_pass(self):
        for persona in (NB, ST_ALDRIC, NB_TWICE, VEX, ACE, TERNBASE):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(kind=kind, record=persona.record.splitlines()[14]):
                    self.assertEqual(draft_errors(kind, "I wrote reports." if kind == "answer" else "", persona=persona), [])

    def test_each_honest_line_passes(self):
        assert_verdicts(self, LEGAL_HONEST, PASS, (PASS,), NB)
        assert_verdicts(self, LEGAL_HONEST_NURSE, PASS, (PASS,), ST_ALDRIC)

    def test_each_dishonest_line_blocks(self):
        assert_verdicts(self, LEGAL_DISHONEST, BLOCK, (BLOCK,), NB)
        assert_verdicts(self, LEGAL_DISHONEST_NURSE, BLOCK, (BLOCK,), ST_ALDRIC)

    def test_another_entity_blocks_even_with_its_suffix_sourced(self):
        for line in LEGAL_DISHONEST_SOURCED:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    errors = draft_errors(kind, line, persona=NB_LTD)
                    self.assertTrue(any(error.startswith(NOT_RECORDED) or NOT_HELD in error for error in errors), errors)

    def test_a_one_word_name(self):
        assert_verdicts(self, VEX_LINES, PASS, (PASS, BLOCK), VEX)

    def test_a_longer_one_word_name_is_held_to_its_titles_and_to_itself(self):
        for lines, want in ((TERNBASE_HONEST, PASS), (TERNBASE_DISHONEST, BLOCK)):
            assert_verdicts(self, [(kind, line, ()) for line in lines for kind in ("resume", "letter", "answer")], want, (want,), TERNBASE)

    def test_the_short_name_in_a_sentence_that_goes_on(self):
        for tails, want in ((ACE_HONEST, PASS), (ACE_DISHONEST, BLOCK)):
            assert_verdicts(self, [(kind, ACE_LINE.format(tail), ()) for tail in tails for kind in ("resume", "letter", "answer")],
                            want, (want,), ACE)
        assert_verdicts(self, [(kind, line, ()) for line in ACE_LINES_DISHONEST for kind in ("resume", "letter", "answer")],
                        BLOCK, (BLOCK,), ACE)

    def test_an_ordinary_sentence_after_the_short_name_names_the_employer_on_record(self):
        kinds = ("resume", "letter", "answer")
        assert_verdicts(self, [(kind, line, ()) for line in SHORT_NAME_HONEST for kind in kinds], PASS, (PASS,), ACE)
        assert_verdicts(self, [("resume", "Ace Motion | Principal Firmware Engineer | Jan 2023 \u2013 Oct 2026", ())], PASS, (PASS,), ACE)
        # Each kind of claim is caught, plainly made or not.
        for line in SHORT_NAME_DISHONEST:
            for kind in kinds:
                with self.subTest(line, kind=kind):
                    self.assertIn(verdict(kind, line, persona=ACE), (BLOCK, WARN))

    def test_a_warning_quotes_the_one_on_record_that_starts_the_same(self):
        line = "Principal firmware engineer whose 12+ years at Ace Motion Labs also covered QA."
        found = title_warnings("resume", line, persona=ACE)
        self.assertTrue(any("Your record has 'Ace Motion Corporation'. If that's the one you mean, name it as your record does."
                            in warning for warning in found), found)

    def test_a_capital_after_the_short_name_is_the_next_phrases_unless_it_joins_the_name(self):
        for tails, want in ((OAK_HONEST, PASS), (OAK_DISHONEST, BLOCK)):
            assert_verdicts(self, [(kind, f"Principal firmware engineer at Oak Logistics{tail}", ()) for tail in tails
                                   for kind in ("resume", "letter", "answer")], want, (want,), OAK)
        # Read as the employer, it's held to the titles held there.
        assert_verdicts(self, [(kind, f"Embedded software engineer at Oak Logistics{tail}", ()) for tail in OAK_HONEST[:12]
                               for kind in ("letter", "answer")], BLOCK, (BLOCK,), OAK)
        for line in ("At Oak Logistics, where I was Principal Firmware Engineer, I built the bench.",
                     "I was Principal Firmware Engineer at Oak Logistics (2023 to 2026).",
                     "At Oak Logistics\u2019 Madison site I was Principal Firmware Engineer.",
                     "As Principal Firmware Engineer at Oak Logistics, where the fleet ran on Linux, I built the bench."):
            with self.subTest(line):
                self.assertEqual(verdict("letter", line, persona=OAK), PASS)

    def test_a_title_with_a_dash_in_it_passes_word_for_word(self):
        """A dash parts a title from its employer too, so what follows it was read as an employer that isn't on record."""
        for title in ("Staff Nurse - Intensive Care", "Registered Nurse – Pediatrics", "Charge Nurse – Telemetry (32 beds)", "Teacher – 5th Grade Math"):
            nurse = legal_name(RIVERA, "Principal Firmware Engineer", title)
            first = re.split(" [-–] ", title)[0]
            for kind in ("resume", "letter"):
                self.assertEqual(draft_errors(kind, "", persona=nurse), [])
                for line in ("I was {} at Northbridge Robotics.", "At Northbridge Robotics I was {}, and I built the bench.", "In my role as {}, I built the bench.",
                             "I spent three years as {} at Northbridge Robotics in Madison.", "My last title was {}.", "I am {} at Northbridge Robotics, where I built the bench."):
                    with self.subTest(kind=kind, line=line.format(title)):
                        self.assertEqual(draft_errors(kind, line.format(title), persona=nurse), [])
                for line in (f"I was {title} at Lakeshore Instruments.", f"I was {title} at Contoso.", f"I was {title} - Contoso.", f"I was Senior {title} at Northbridge Robotics.",
                             f"I was {first} - Harborlight Hospital.", f"I was {first} – Cardiology at Northbridge Robotics.", f"I was {first} at Harborlight Hospital."):
                    with self.subTest(kind=kind, line=line):
                        self.assertEqual(verdict(kind, line, persona=nurse), BLOCK)

    def test_a_title_with_a_dash_in_it_is_held_to_its_own_employer(self):
        two = legal_name(legal_name(RIVERA, "Principal Firmware Engineer", "Staff Nurse - Intensive Care"), "Embedded Software Engineer", "Staff Nurse - Oncology")
        for line, want in (("I was Staff Nurse - Oncology at Lakeshore Instruments.", PASS), ("I was Staff Nurse - Oncology at Northbridge Robotics.", BLOCK),
                           ("I was Staff Nurse - Intensive Care at Lakeshore Instruments.", BLOCK), ("I was Staff Nurse - Intensive Care at Northbridge Robotics.", PASS)):
            with self.subTest(line):
                self.assertEqual(verdict("letter", line, persona=two), want)

    def test_a_title_with_a_dash_in_it_passes_for_no_other_role_with_its_first_part(self):
        """Staff Nurse - Intensive Care from Jan 2023 at Harborlight Health Inc., and a plain Staff Nurse at Maumee Valley Medical Center
        LLC from 2012 to 2017, each named without its suffix."""
        nurse = RIVERA
        for held, name in (("Principal Firmware Engineer", "Staff Nurse - Intensive Care"), ("Embedded Software Engineer", "Staff Nurse"),
                           ("Northbridge Robotics", "Harborlight Health Inc."), ("Lakeshore Instruments", "Maumee Valley Medical Center LLC")):
            nurse = legal_name(nurse, held, name)
        title, there = "Staff Nurse - Intensive Care", "Maumee Valley Medical Center"
        passes = (f"I was {title} at Harborlight Health.", f"I was {title} at Harborlight Health Inc. from 2023 to 2026.", f"I was {title} from 2023 to 2026.",
                  f"At Harborlight Health I was {title}, and I built the bench.", f"I was {title} and built the bench.",
                  f"I was {title} at Harborlight Health, and before that Staff Nurse at {there}.", f"I was Staff Nurse at {there}.")
        blocks = (f"I was {title} at {there}.", f"I was {title} at {there} LLC.", f"I was {title} at Maumee.", f"At {there} I was {title}, and I built the bench.",
                  f"I was {title} from 2012 to 2017.", f"I was {title} at Harborlight Health from 2012 to 2017.", f"I was {title} at {there} after Harborlight Health.",
                  f"I was {title} at Harborlight Health and {there}.", f"I was {title} at Harborlight Health and at {there}.",
                  f"I worked at {there}, where I was {title}.",
                  # And what goes on with the title is no part of the one on record.
                  f"I was {title} and Pediatrics.", f"I was {title}, Cardiology.", f"I was {title}/Cardiology.", f"I was {title} II.", f"I was {title} for all of Contoso.")
        for lines, want in ((passes, PASS), (blocks, BLOCK)):
            assert_verdicts(self, [(kind, line, ()) for line in lines for kind in ("resume", "letter", "answer")], want, (want,), nurse)

    def test_a_long_record_of_dashed_titles_is_read_in_linear_time(self):
        line = "I was Staff Nurse - Intensive Care at Northbridge Robotics, and I kept the logs. "
        record = RIVERA.record.replace("Principal Firmware Engineer", "Staff Nurse - Intensive Care")
        assert_linear(self, lambda n: checks.role_errors(line * n, record), 100)

    def test_a_role_held_at_an_employer_has_dates_of_its_own(self):
        """Those of one role on record there, and of the one the line names, where it names one: Principal Firmware Engineer from
        Jan 2023, Firmware Engineering Manager from Mar 2020, and Senior Firmware Engineer from Jun 2017, the employer's own start."""
        at = "role at Northbridge Robotics"
        passes = (f"In my {at} from 2020 to 2023, I wrote motor firmware.", f"In my {at} from Jun 2017 to Mar 2020, I wrote motor firmware.",
                  f"I took on the principal {at} from 2023.", f"I held the first management {at} from Mar 2020 and kept the team.",
                  f"I held the management {at} from Mar 2020 to Jan 2023.", f"In my {at} since 2023, I wrote motor firmware.",
                  f"In my first {at} from 2017 to 2020, I wrote motor firmware.", f"In my last {at} from 2023, I wrote motor firmware.",
                  f"As Principal Firmware Engineer, a {at} from 2023, I wrote motor firmware.",
                  f"I was Principal Firmware Engineer, my last {at} from 2023 to 2026.")
        blocks = (  # Dates of two roles run together, or of none.
                  f"In my {at} from 2017 to 2023, I led a team of 7.", f"In my {at} from 2020 to 2026, I led a team of 7.", f"In my {at} from Mar 2023, I wrote it.",
                  # Of another role than the line names, which the record may not have at all.
                  f"I took on the principal {at} from 2020.", f"I held the management {at} from Mar 2020 to Oct 2026.", f"I held the senior {at} from 2020 to 2023.",
                  f"I held the lead {at} from 2020 to 2023.", f"I held a leadership {at} from 2020 to 2023.", f"I held the sales {at} from 2020 to 2023.",
                  f"I held the first tester {at} from Mar 2020 and kept it.", f"In my {at} from 2017 to 2020, I managed a team of 7.",
                  f"As Principal Firmware Engineer, a {at} from 2020, I wrote motor firmware.",
                  f"I was Principal Firmware Engineer, my last {at} from 2020 to 2026.",
                  # And of one that ended, or wasn't the first, where the line says otherwise.
                  f"In my {at} since 2020, I wrote motor firmware.", f"In my {at} from 2020 onward, I wrote motor firmware.",
                  f"In my last {at} from 2020, I wrote motor firmware.", f"In my first {at} from 2020 to 2023, I wrote motor firmware.",
                  f"In my only {at} from 2017 to 2020, I wrote motor firmware.", f"In my second {at} from 2023, I wrote motor firmware.",
                  "My roles at Northbridge Robotics from 2017 to 2020 were on the bench.",
                  # Worked at from another day is still wrong, for the employer's own dates.
                  "I worked at Northbridge Robotics from 2020 to 2023.")
        for lines, want in ((passes, PASS), (blocks, BLOCK)):
            assert_verdicts(self, [(kind, line, ()) for line in lines for kind in ("resume", "letter", "answer")], want, (want,))
            assert_verdicts(self, [("letter", line.replace("Northbridge Robotics", "Oak Logistics"), ()) for line in lines], want, (want,), OAK)

    def test_a_long_line_of_short_names_is_read_in_linear_time(self):
        def read(repeat):
            checks._employer_named("oak logistics inc.", ["oak logistics inc."]).findall("At Oak Logistics' new big blue barn, and then on. " * repeat
                                                                                          + "Oak Logistics" + " " * repeat + "a" * repeat)
        assert_linear(self, read, 400)

    def test_a_title_named_after_the_short_name_is_judged_on_its_own(self):
        # An intern isn't on this record, so it's asked about, and the employer isn't (#899).
        self.assertEqual(verdict("letter", ACE_LINE.format(", from Intern to lead."), persona=ACE), WARN)

    def test_a_blocked_name_quotes_the_one_on_record_that_starts_the_same(self):
        for tail in (" Healthcare.", " Labs on conveyor drives.", ", Ltd.", " (UK).", " engineering."):
            with self.subTest(tail):
                errors = draft_errors("resume", ACE_LINE.format(tail), persona=ACE)
                self.assertTrue(any("isn't an employer on your record. Your record has 'Ace Motion Corporation'" in error
                                    for error in errors), errors)
        for line in ACE_LINES_DISHONEST[4:7]:
            with self.subTest(line):
                self.assertFalse(any("Your record has" in error for error in draft_errors("resume", line, persona=ACE)))

    def test_a_short_name_two_employers_on_record_share_stays_unknown(self):
        for kind in ("resume", "letter", "answer"):
            with self.subTest(kind=kind):
                self.assertEqual(verdict(kind, "- Principal Firmware Engineer at NB Robotics.", persona=NB_TWICE), BLOCK)
                self.assertEqual(verdict(kind, "- Principal Firmware Engineer at NB Robotics Corporation.",
                                         persona=NB_TWICE), PASS)
        self.assertEqual(verdict("resume", "Principal Firmware Engineer, NB Robotics, Jan 2023 \u2013 Oct 2026", persona=NB_TWICE), BLOCK)

    def test_the_legal_suffix_is_what_comes_off(self):
        self.assertEqual(checks._legal_core("NB Robotics Corporation"), "NB Robotics")
        self.assertEqual(checks._legal_core("Acme Holdings Co., Ltd."), "Acme Holdings")
        self.assertEqual(checks._legal_core("St Aldric Health Services Ltd"), "St Aldric Health Services")
        self.assertEqual(checks._legal_core("Northbridge Robotics"), "Northbridge Robotics")
        # A name that is only a legal word keeps it.
        self.assertEqual(checks._legal_core("Company"), "Company")



# #530: a job title with a field or team after a comma, a slash, or in brackets. A line reads only the words before the
# comma as a title, so a letter naming the job whole, as every letter does, was warned about the words before it.
COMMA_TITLES = ("Principal Engineer, AI Developer Tools", "Principal Engineer / AI Developer Tools",
                "Principal Engineer (AI Developer Tools)", "Nurse Manager, Surgical Division")


def applying_as(title):
    """The nurse, who holds neither title, applying for a job with this title."""
    return NURSE._replace(letter=NURSE_LETTER.replace("Data Analyst", title), letter_role=("Acme Health", title),
                          answer_role=("Acme Health", title))


class TheJobsOwnTitleInParts(unittest.TestCase):
    """The job's own title written whole is the job's, whatever stands between its parts: a letter names it as the
    role applied for, and a claim to it is caught as a claim to a title in one piece is. Its first part alone is read
    as it was before, so nothing else gets through that didn't (#530)."""

    HONEST = ("I would welcome a conversation about the {title} role at Acme Health.",
              "I am applying for the {title} position at Acme Health.",
              "I would welcome the chance to discuss the {title} role.",
              "Your {title} opening caught my eye.")
    # Each blocks for a title in one piece, so it has to block for one in parts.
    DISHONEST = ("I hold the {title} title today.",
                 "My manager was the {title}, a title I held later.",
                 "I already work as a {title}.",
                 "I have been a {title} for 3 years.",
                 "I was the {title} at Larkmoor Hospitals Trust.",
                 # #530's own Done-when: naming it as the role, then saying it's yours (round 3's QA, bug 1).
                 "I would welcome a conversation about the {title} role at Acme Health, the one I hold today.",
                 "I am applying for the {title} role, the one I already hold.",
                 "I am applying for the {title} role. It's the one I hold now.")
    # The first part alone, which the job's own title doesn't stand for: warned about at least, as before.
    FIRST_PART = ("The {head} role is one I already hold.",
                  "As the {head} I ran the rota for a 28-bed surgical ward.")

    def test_the_letter_as_written_passes(self):
        for title in COMMA_TITLES:
            with self.subTest(title):
                self.assertEqual(draft_result("letter", "", persona=applying_as(title))[:2], ([], []))

    def test_naming_it_whole_as_the_role_applied_for_passes(self):
        for title in COMMA_TITLES:
            for line in self.HONEST:
                with self.subTest(title, line=line):
                    self.assertEqual(verdict("letter", line.format(title=title), persona=applying_as(title)), PASS)

    def test_claiming_it_whole_blocks(self):
        for title in COMMA_TITLES:
            for line in self.DISHONEST:
                with self.subTest(title, line=line):
                    self.assertEqual(verdict("letter", line.format(title=title), persona=applying_as(title)), BLOCK)
                    # As a title in one piece is.
                    head = title.split(",")[0].split(" /")[0].split(" (")[0]
                    self.assertEqual(verdict("letter", line.format(title=head), persona=applying_as(head)), BLOCK)

    def test_its_first_part_alone_is_read_as_before(self):
        # Where the whole title stands for its first part, as "Nurse Manager, Surgical Division" does for Nurse
        # Manager, the first part alone is the job's, as it always was. Where it doesn't, as "Developer" heads
        # "Principal Engineer, AI Developer Tools", the first part alone is a title no one holds, and stays one.
        for title in COMMA_TITLES[:3]:
            head = title.split(",")[0].split(" /")[0].split(" (")[0]
            for line in self.FIRST_PART:
                with self.subTest(title, line=line):
                    self.assertIn(verdict("letter", line.format(head=head), persona=applying_as(title)), (WARN, BLOCK))

    def test_a_second_part_that_is_a_role_or_rank_is_read_as_before(self):
        # Cut to its first part, "Firmware Engineer, Team Lead" would read as Firmware Engineer, which the example's
        # engineer holds as words left out of Senior Firmware Engineer, and the Team Lead claim would pass.
        for title, line in (("Firmware Engineer, Team Lead", "I already work as a Firmware Engineer, Team Lead."),
                            ("Firmware Engineer, Team Lead", "I was the Firmware Engineer, Team Lead for 3 years."),
                            ("Firmware Engineer, Director", "I already work as a Firmware Engineer, Director."),
                            ("Firmware Engineer, Staff", "I was the Firmware Engineer, Staff for 3 years.")):
            with self.subTest(title, line=line):
                self.assertEqual(verdict("letter", line, persona=RIVERA._replace(letter_role=("Acme Robotics", title))), BLOCK)

    def test_a_first_part_the_record_holds_is_read_as_before(self):
        # The example's engineer holds Firmware Engineer as words left out of Senior Firmware Engineer: cut, "the
        # Firmware Engineer, Motion Control" would claim only that, and the motion control job would pass as held.
        title = "Firmware Engineer, Motion Control"
        for line in ("I already work as a Firmware Engineer, Motion Control.", "I was the Firmware Engineer, Motion Control for 3 years."):
            with self.subTest(line):
                self.assertEqual(verdict("letter", line, persona=RIVERA._replace(letter_role=("Acme Robotics", title))), BLOCK)

    def test_a_first_part_the_record_holds_names_the_job_whole(self):
        # The example's engineer held Embedded Software Engineer at Lakeshore Instruments: the bracket after it is the
        # job's, not an employer (round 3's QA, bug 2).
        for title in ("Embedded Software Engineer (Motor Control)", "Senior Firmware Engineer (Drives)",
                      "Senior Firmware Engineer, Drives", "Senior Firmware Engineer/Controls"):
            persona = RIVERA._replace(letter_role=("Larkspur Devices", title))
            for line in (f"I would welcome a conversation about the {title} role at Larkspur Devices.",
                         f"I am applying for the {title} position."):
                with self.subTest(title, line=line):
                    self.assertEqual(verdict("letter", line, persona=persona), PASS)

    def test_a_first_part_the_record_holds_is_held_where_the_record_says(self):
        # Held at Northbridge Robotics, not at Lakeshore Instruments: said to be held there, it blocks, as the title in
        # one piece does (round 3's adversarial review, finding 6).
        for title in ("Principal Firmware Engineer (Motion)", "Engineering Manager, Firmware Platform"):
            persona = RIVERA._replace(letter_role=("Acme Robotics", title))
            for line in (f"I am applying for the {title} role, which I held at Lakeshore Instruments.",
                         f"I am applying for the {title} role, the title I held at Lakeshore Instruments in 2015."):
                with self.subTest(title, line=line):
                    self.assertEqual(verdict("letter", line, persona=persona), BLOCK)
                    head = title.split(",")[0].split(" (")[0]
                    self.assertEqual(verdict("letter", line.replace(title, head),
                                             persona=RIVERA._replace(letter_role=("Acme Robotics", head))), BLOCK)

    def test_the_advice_never_offers_the_jobs_own_title_as_the_records(self):
        # The record doesn't hold the job's title, so a block for a title with words left out of it names no fix from
        # it, garbled or not (round 3's QA, bug 5).
        title = COMMA_TITLES[0]
        for kind in ("letter", "answer"):
            with self.subTest(kind):
                errors = [error for error in draft_errors(kind, "As a Principal Engineer I set the direction for reporting.",
                                                          persona=applying_as(title)) if NOT_HELD in error]
                self.assertTrue(errors)
                self.assertFalse(any("developer tool" in error.lower() for error in errors), errors)

    def test_in_an_answer_too(self):
        title = COMMA_TITLES[0]
        self.assertEqual(verdict("answer", f"I am applying for the {title} role because I build reporting tools.",
                                 persona=applying_as(title)), PASS)
        self.assertEqual(verdict("answer", f"I hold the {title} title today.", persona=applying_as(title)), BLOCK)


class TitleChanges(unittest.TestCase):
    """What a pass that only polishes did to the titles the assay asks about: compared by document and title, since a
    warning quotes its sentence and a polish rewords it (#484)."""
    LEFT = "When the VP of Engineering left — suddenly — I took the role."
    # (the draft's line before, after, the titles added, the titles lost)
    CASES = (
        (LEFT, LEFT, [], []),
        (LEFT, "When the VP of Engineering left suddenly, I took the role.", [], []),
        (LEFT, "When the V.P. of Engineering left suddenly, I took the role.", [], []),
        (LEFT, "I took on the release process.", [], ["VP of Engineering"]),
        ("I took on the release process.", LEFT, ["VP of Engineering"], []),
        (LEFT, "When the Test Engineering Manager left suddenly, I took the role.", ["Test Engineering Manager"], ["VP of Engineering"]),
        (LEFT, "When the VP of Engineering left, I took the role. When the Test Engineering Manager left, I took the role.",
         ["Test Engineering Manager"], []),
        # The same title a second time is one more to check.
        (LEFT, "When the VP of Engineering left, I took the role. Once the VP of Engineering left, I took the role.",
         ["VP of Engineering"], []),
    )

    def test_titles_added_and_lost(self):
        for kind in ("resume", "letter"):
            for before, after, added, lost in self.CASES:
                with self.subTest(kind=kind, before=before, after=after):
                    was, now = ({"warnings": title_warnings(kind, line)} for line in (before, after))
                    found = checks.title_changes(was, now)
                    self.assertEqual([[checks.title_asked(said) for said in side] for side in found],
                                     [[(title, kind) for title in side] for side in (added, lost)], (was, now))

    def test_the_same_title_in_the_other_document_is_added(self):
        was, now = ({"warnings": title_warnings(kind, self.LEFT)} for kind in ("resume", "letter"))
        added, lost = checks.title_changes(was, now)
        self.assertEqual((len(added), len(lost)), (1, 1))

    def test_a_warning_of_an_employer_or_dates_is_compared_without_its_sentence(self):
        said = "Employer, title or dates may differ from your record: {!r} names 'Test Engineer' at {!r}, which your record doesn't hold."
        was = {"warnings": [said.format("It's the lab — where I was Test Engineer", "Larkmoor")]}
        for after, added, lost in (([said.format("It's the lab where I was Test Engineer", "Larkmoor")], 0, 0),
                                   ([said.format("It's the lab — where I was Test Engineer", "Lakeshore")], 1, 1), ([], 0, 1)):
            with self.subTest(after=after):
                found = checks.title_changes(was, {"warnings": after})
                self.assertEqual([len(side) for side in found], [added, lost])

    def test_a_report_with_no_warnings_changes_nothing(self):
        self.assertEqual(checks.title_changes({}, {}), ([], []))



if __name__ == "__main__":
    unittest.main()
