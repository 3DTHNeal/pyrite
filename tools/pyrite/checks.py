"""The fact checker: deterministic gates between a tailored draft and "ready to apply".

Errors block the draft. Warnings are shown on the dashboard for you to read.
The rules restate profile/facts.md: only claim what's there, keep numbers as
measured, never use anything on the do-not-use list.

The checks that know nothing about resumes are in the `assay` package beside this one. This module adds what's
particular to Pyrite: the workspace's files and [guard] rules, a resume's name line, contact line and roles, a letter's
date and requisition number, page limits, and which drafter built a document.
"""
import ast
import bisect
import functools
import itertools
import json
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Set
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple, cast

from assay import __version__ as ASSAY_VERSION
from assay import binding, claims, seal
from assay.factbank import source_body as _source_body
from assay.factbank import unsupported_claims, without_contact
from assay.links import link, own_links
from assay.names import JOIN, PLAIN_NAME, confidential, flexible, respelled, term_pattern, widen
from assay.names import unguarded_terms as _unguarded_terms
from assay.numbers import NOT_MEASURED, NUMBER, Quantity, number_errors, number_findings
from assay.numbers import Evidence as NumberEvidence
from assay.numbers import Policy as NumberPolicy
from assay.numbers import evidence as number_evidence
from assay.numbers import holds as number_held
from assay.numbers import quantities as number_quantities
from assay.terms import CALENDAR_WORDS, WORD, borrowed_terms, known_term, named_terms, novel_terms, vocabulary
from assay.text import BLANK, COMMENT, PLACEHOLDER, disguises, matchable, set_aside

from . import aiusage, employer_forms, figures, nearby, score, ties, units
from . import confirmed as confirmations
from .store import ROOT, SENT_BUILD, SENT_FOLDER, UnreadableFile, refuse_guard, refuse_nuls, sent_copies, source_bytes, source_text, unreadable
from .util import company_key

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# A date alone on its line is a letter's date, which may be any day. A date inside a sentence is a claim like any other.
# Written any common way: November 15, 2026, Nov. 15th, 2026, 15 November 2026 or 2026-11-15.
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?"
          r"|Nov(?:ember)?|Dec(?:ember)?)\.?")
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
DATE_LINE = re.compile(
    rf"(?m)^[ \t]*(?:{_MONTH}\s+{_DAY},?\s+\d{{4}}|{_DAY}\s+(?:of\s+)?{_MONTH},?\s+\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})[ \t]*$"
)
# The drafter is the builder plus the writing rules it enforces. Bump this when either changes in a way
# that shows in the documents, and say what changed under "Drafter versions" in docs/resume-playbook.md.
# Every .docx and .pdf carries its drafter version, so a folder's files can be told apart from older ones.
DRAFTER_VERSION = "3"
# Pyrite's own rules on top of the assay package: titles, roles, a letter's company and requisition. Bump this whenever
# a change here could turn a pass into a block or back. A pass records it with the package's version, so a ready draft
# passed by an older checker shows as changed until it's checked again, and so does the example's AI usage review until
# tools/seal_example_review.py seals it again. 2 checks titles and the company applied to,
# 3 binds each number to the fact a sentence cites, once the fact bank gives its facts ids, and 4 reads a draft's notes
# and citations in the order the builder takes them out, checks titles in headings, and holds a letter's roles, and
# role lines set apart by commas or dashes, to the record. 5 approves only the titles the sources claim for the
# candidate, checks the numbers of a denial, sets the job's title aside only on a resume's headline, and holds role
# lines in any order and with any separator to the record. 7 reads a title in lowercase or capitals wherever it stands
# as a claim unless the line plainly gives it to someone else, approves one from the sources only where a line plainly
# says the candidate held it, reads a second negative before a denied claim as making it, holds an employer's dates to
# its heading and role dates in more sentence forms, pairs a title with an employer named before it, and gives the
# job's title only as the role applied for. 8 reads a title as someone else's in more of the ways an honest draft
# gives it away, set off by commas after the person who held it or owning something among them, and a plain denial of
# holding one as no claim, and approves no title from a source line that gives it to someone else or names it as a goal,
# from a section for other people or goals, or from a term alone on its line. Leaving words out of a title keeps its
# head noun and any word that lowers its rank, such as Deputy, Assistant, Vice, Acting, Intern or Fractional, written
# before it or after. Partner, principal, chair, dean, professor, lecturer, leader, board member, product owner, SWE and
# short forms such as V.P., Dir. and Prin. are read as titles. "Your" after a word that claims a title, a denial opened
# by a word that says it was held, a word such as "other" or "peer" that puts the candidate among those a title names,
# and what a denial says was held instead are claims. A title with more than APPLYING_REACH characters of its clause
# before it, or of its sentence after it, isn't read as the role applied for.
# 8 also reads a \b in double quotes in search.toml as written, so a contraction
# denies, reads a negative before a word for difficulty or inexperience, or after a claim about it, as making it,
# names the job's title only in a frame that applies for it, pairs a title with an employer named as subject, after
# "by", as a possessive or later in its clause, holds role dates in more forms, and holds a letter's signature to your
# name.
# 9 reads the jobs of other fields as titles, a title as someone else's where the line names who held it, a denial in a
# title's words, a claim after a denial, a rank or field written after a title, and a fact bank's hedge after one.
# 9 also reads a denial written with a curly apostrophe, "haven’t", as one with a straight one, and a denial that praises
# with an idiom, "haven't forgotten", "no problem", "never found X hard", or asks, "Who hasn't X?", as a claim.
# It pairs a title with an employer named before "where I was" or "had me as".
# It reads the job's title as held when the words right after it say so, a title before "experience" as a claim, and the
# job's title named as the application beside an employer in a clause of its own as no claim.
# It holds a role's length before its title or after "of", "into 2023", "from 2017 and", fiscal years and a sentence
# naming two dated roles, role by role, to the record.
# 10 approves no title from a fact bank's role line whose other parts say it was only sought, hedge it or give it to
# someone else, and keeps a word there that lowers it.
# 11 keeps a confirmed line that says what was done beside a title, such as "Staff Engineer, led the HIL bench".
# It pairs a title with the company applied to from a later sentence that makes the reader or the company the
# employer: "You hired me as", "your firmware engineer", "under you", "of yours", "on that team", "a former employee".
# It reads a colleague's title as taken over when its holder left and the candidate was given it, handed it, won it or
# was promoted, with the title before a name set off after it, or in one word in lowercase: "When the matron left, I
# replaced her". "Took over the weekly reports" takes over no one's people.
# A one-word name listed under "Do not use" is split by a space only where neither side is a word of its own: "her on"
# isn't Heron.
# A line shaped like a role under a heading over licences, as "Registered Nurse (NMC), 2012 – present" under
# "## Certifications", may be a line the master resume lists under one.
# A plain lack of your own denies an unsupported claim: "I lack X", "I am missing X", "X is something I don't have",
# "Neither I nor my team held X", and "neither ... nor" is one negative. A lack after the claim negates it again.
# 12: a title or employer the line doesn't plainly claim is a warning, shown and not blocking, that quotes the line
# (s2-warn). What still blocks: a title claimed in so many words ("I was", "as", "became", "promoted to", "held", "my
# role as", "former", "years as"), role headings, role lines and the headline, a title held at an employer the record
# doesn't have or at the company applied to, in the clause that claims it, and dates given to a role.
# 13: with the AI usage review's lines among the sources, a number or term that only they give counts only in a
# sentence that states the line or cites it, so "168" from a line about commits can't back "cut build times by 168
# minutes". The review's own fact lines are held to the figures of the evidence they cite, so a review checked before is
# out of date until it's run again.
# 14: an employer on record under its legal name, "NB Robotics Corporation", is that employer named without the suffix
# or with it shortened, "NB Robotics" or "NB Robotics Corp.", where no name goes on after it and no other employer on
# record starts the same way (#508). So a title held there passes, and one held elsewhere, or dates the record doesn't
# give it, block as at the full name.
# 15: that short name is the employer only where what follows it can't make another name (an allow-list, read in the
# line itself), a claim that a job title in parts is yours ("..., the one I hold today") is caught as one in one piece
# is, and a bracket after a held title naming the job whole is no employer (#508, #530).
# 16: a name under "Do not use" run into a number or an underscore, "SkyLift900" or "bluebird_v2", is the name, whatever
# terms are approved (#482), and a line that gives an amount or a count beside a title is more than a bare title, so one
# you confirmed counts (#570).
# 17: a win over an event the sources give as less, "Won the ICRA 2024 Best Paper Award" where they say finalist, blocks
# a draft instead of warning, and a line confirmed as honest passes it as it does a title (#736).
# 18: a letter that asks for a meeting may say how long, "Could we take 30 minutes to talk", which claims nothing, and
# a title you told things to or that work went to, "gave project updates to the VP", is someone else's.
# 19: each thing a sentence says was won is judged, so a true win hides no false one beside it (#840); a line that says
# more than its own fact (#870), claims what your facts rule out (#869) or stands under the wrong employer (#751) is worth
# a look; and an answer and a letter may name the job's own town and state and the United States (#871, #872).
# 20: a number your sources give only in a date is worth a look, and a number they give in words is theirs (#905).
# 21: an answer is read with its question: a yes that names nothing of yours, to a plain question about a tool your sources
# don't name, claims the tool, and so does the tool's name in lowercase (#925).
# 22: a draft's pass covers the company and title it was checked for (#782); an answer that claims the employer's product or
# the job's skill in three more shapes blocks (#850), as does a first after a lower placing (#734), and one opening with the
# job's own town doesn't (#910); an employer's short name is read to where the sentence goes on (#899); a resume line that
# only says what you lack (#927), what's still "expected" by a month gone by (#880), and a range's or a bracket's count your
# sources give only in a date (#915) are worth a look.
# 23: what only the master resume or letter gives, a language the fact for that work doesn't name, and a bullet no source says
# anything like are worth a look; "5 medium issues" are the "5 medium findings" of a fact. Nothing blocks that didn't.
# 24: a draft is held to its posting.md as well as the job's text, so a skill copied from either blocks, and a pass covers that
# file (#782). Worth a look: a figure the number check reads past, "x8" or "2/3" (#285), a bullet under another role at the
# same employer (#910), a lesser win on a line confirmed for its title (#734), another tool where a fact names one, and a long
# bullet that only shares a few words with a fact (#944).
# 25: a sentence of a letter or an answer that reads the same as a line confirmed for it claims no tie to the job's town
# that needs a source.
# 26: a figure is held to your sources by what it says, "x8", "7-figure", "2/3" or "$3.000.000", and "35-percent" is 35%
# (assay 1.11, #285); an unsupported claim or a confidential figure is found however its percentage is written, "35 percent"
# or "35%" (#285); a job or an address over several lines of your sources backs a tie to its town (#951).
# The reason is said in short on the line itself too, so two branches that both raise this conflict when they merge,
# rather than sharing one number (#831). After changing this, run tools/seal_example_review.py.
CHECKS_VERSION = "26"  # 26: a figure is judged by what it says, however it's written
CHECKER_VERSION = f"{ASSAY_VERSION} + pyrite {CHECKS_VERSION}"
# The name the checker is kept under in a pass's record of its sources. It reads as a sentence where the dashboard
# lists what changed: "the assay changed after it passed".
CHECKER_KEY = "the assay"
# Wording that recruiters and screening tools now read as machine-written or empty. Warned, never blocked.
CLICHE = re.compile(
    r"\b(?:spearhead(?:ed|ing|s)?|leverag(?:ed|ing|es)?|orchestrat(?:ed|ing|es)?|honed|streamlin(?:ed|ing|es)?|"
    r"results[- ]driven|results[- ]oriented|synerg\w*|passionate|dynamic|proven track record|thought leader|"
    r"self[- ]starter|go[- ]getter|detail[- ]oriented|fast[- ]paced|cutting[- ]edge|best[- ]in[- ]class|"
    r"I am (?:excited|thrilled) to apply)\b",
    re.I,
)
EM_DASH = "—"
LETTER_WORDS_MAX = 350  # a letter longer than this is the one readers say they stop reading
# Titles that open a line as a claim: "Head of firmware for the company." The first word of a sentence is otherwise
# taken as capitalized only because it comes first.
TITLE_WORDS = {"director", "head", "chief", "president", "vice"}
# A job title is a claim of its own: each word of "Senior Principal Firmware Engineer" can be in the sources while the
# title never was. A phrase reads as a title wherever a role noun heads it, in capitals or not (_spans, below). It has
# to be a title the candidate held, or that one with words left out: "Principal Engineer" from "Principal Firmware
# Engineer". Decided in #78; docs/assay.md has the reasoning.
ROLE_NOUNS = {
    "engineer", "developer", "programmer", "manager", "director", "lead", "head", "architect", "scientist", "researcher",
    "officer", "president", "vp", "chief", "analyst", "designer", "administrator", "consultant", "specialist",
    "technician", "fellow", "supervisor", "coordinator", "intern", "founder", "svp", "evp", "avp", "cto", "ceo", "coo",
    "cfo", "cio", "ciso", "cpo", "cmo", "cso", "cdo", "cro", "partner", "chairman", "chairwoman", "chairperson", "chair",
    "dean", "swe", "sde", "professor", "lecturer", "principal",
    # The jobs of other fields, which name a job in lowercase as in capitals and rarely anything else (#403). Any other
    # word shaped like one, as "physiotherapist", "statistician" or "radiographer" are, heads a title in capitals or after a
    # rank (_agent_noun, below), and a word that names a thing as often heads one only after the words that make it
    # one, in COMPOUND_ROLES.
    "nurse", "matron", "midwife", "surgeon", "paramedic", "physician", "clinician", "pharmacist", "physiotherapist",
    "therapist", "dentist", "psychologist", "dietitian", "accountant", "auditor", "actuary", "bookkeeper", "treasurer",
    "comptroller", "underwriter", "attorney", "lawyer", "solicitor", "barrister", "paralegal", "counsel", "notary",
    "teacher", "tutor", "educator", "librarian", "superintendent", "foreman", "surveyor", "secretary", "receptionist",
    "banker", "economist", "statistician", "journalist", "electrician", "plumber", "carpenter", "sergeant", "lieutenant",
    "colonel", "admiral", "corporal", "proprietor",
    # And the common ones no ending marks as jobs (#421).
    "doctor", "gp", "registrar", "veterinarian", "firefighter", "detective",
}
# Role nouns that head a title only after one of these words: "Board Member" and "Product Owner", not "team member" or
# "code owner" (#386). So do the words that name a thing, or anyone at all, as often as a job: "Ward Sister", not "a
# sister team"; "Nurse Practitioner", not "a practitioner of TDD"; "Head Chef", not "provisioned with Chef"; "technical
# writer", not "a CSV writer"; "air traffic controller", not "the motor controller" (#403).
COMPOUND_ROLES = {
    "member": {"board"}, "owner": {"product", "business"},
    "sister": {"ward", "nursing", "senior", "junior", "night", "theatre", "charge", "deputy"},
    "practitioner": {"nurse", "general", "advanced", "family", "medical", "clinical", "health", "dental", "independent",
                     "operating", "lead", "senior"},
    "investigator": {"principal", "clinical", "co", "special", "private", "fraud", "claims", "insurance", "criminal",
                     "research"},
    "chef": {"head", "sous", "executive", "pastry", "line", "private", "personal", "commis", "development"},
    "clerk": {"ward", "court", "law", "town", "city", "medical", "legal", "accounts", "payroll", "admissions", "billing",
              "records", "filing", "shipping", "receiving", "bank", "parish", "unit"},
    "worker": {"social", "care", "support", "case", "youth", "key", "community", "outreach", "health"},
    "assistant": {"executive", "personal", "administrative", "teaching", "medical", "dental", "nursing", "healthcare",
                  "care", "legal", "physician", "pharmacy", "veterinary", "laboratory", "editorial"},
    "representative": {"sales", "customer", "service", "account", "field", "medical", "union", "support",
                       "pharmaceutical"},
    "steward": {"data", "flight", "union", "shop"},
    "advocate": {"patient", "developer", "customer", "client", "family", "legal"},
    "coach": {"agile", "executive", "career", "leadership", "performance", "head", "assistant", "sales"},
    "trainer": {"clinical", "corporate", "technical", "personal", "athletic", "sales", "software"},
    "writer": {"technical", "content", "grant", "copy", "medical", "staff", "proposal", "ux", "speech"},
    "editor": {"managing", "copy", "technical", "news", "features", "commissioning", "contributing", "executive", "senior"},
    "producer": {"executive", "associate", "senior", "line", "music", "news", "digital", "content", "game", "assistant",
                 "video"},
    "planner": {"production", "financial", "event", "wedding", "media", "urban", "transport", "demand", "supply",
                "capacity", "workforce", "maintenance", "discharge"},
    "buyer": {"senior", "lead", "media", "retail", "procurement", "category", "fashion", "assistant"},
    "broker": {"insurance", "mortgage", "customs", "stock", "estate", "freight"},
    "controller": {"financial", "group", "project", "traffic", "budget", "credit", "divisional"},
    "operator": {"machine", "camera", "forklift", "crane", "radio", "plant", "equipment", "drone", "sound", "tour",
                 "switchboard"},
    "mechanic": {"aircraft", "auto", "automotive", "diesel", "maintenance", "fleet", "bicycle", "marine", "motorcycle"},
    "driver": {"delivery", "truck", "lorry", "taxi", "van", "forklift", "hgv", "ambulance", "courier"},
    "pilot": {"airline", "commercial", "helicopter", "chief", "military", "charter", "cargo"},
    "commander": {"incident", "wing", "squadron", "company", "platoon", "fleet", "base", "watch", "unit", "ground"},
    "recruiter": {"technical", "senior", "lead", "talent", "corporate", "agency", "executive", "healthcare", "campus",
                  "university", "nurse"},
    "visitor": {"health"},
    "resident": {"medical", "surgical", "chief", "senior", "junior", "pediatric", "paediatric"},
    "instructor": {"flight", "clinical", "driving", "fitness", "lead", "senior", "adjunct", "course", "laboratory", "lab",
                   "technical", "certified"},
    # "army captain", not the captain of a robotics team (#421).
    "captain": {"army", "navy", "naval", "marine", "marines", "infantry", "artillery", "cavalry", "air", "group", "flight",
                "airline", "sea", "ship", "boat", "fishing", "harbour", "harbor", "port", "river", "fire", "police"},
}
# Role nouns that head a title in capitals inside a sentence, or in a run of capitals, but not in lowercase and not
# capitalized only because they open one: "a Member of Technical Staff", "Owner of Fernway Analytics", "I was Sister on
# the ward", not "a member of the platform team" or "Owner of the billing pipeline." opening a resume's line (#403).
CAPITAL_ROLES = {"owner", "member", "sister", "captain"}
# Role nouns of COMPOUND_ROLES that name a thing in lowercase more often than a job, even after the words that make them
# one: "the capacity planner", "the machine operator interface", "a technical editor plugin", "served as incident
# commander". They head a title in capitals, after a rank or where the words around say it's a job: "Capacity Planner",
# "senior machine operator", "worked as a machine operator" (#403).
THING_ROLES = {"planner", "controller", "operator", "editor", "producer", "driver", "assistant", "worker", "writer",
               "commander", "trainer"}
# Endings of words that name what someone does for a living, as "physiotherapist", "statistician" and "radiographer" do,
# but not what they believe or enjoy: a word with one heads a title in capitals or after a rank (#403).
AGENT_ENDINGS = ("ist", "ician", "grapher")
NOT_AGENTS = {
    "twist", "wrist", "heist", "hoist", "joist", "moist", "foist", "waist", "schist", "grist", "whitelist", "delist",
    "relist",
    "buddhist", "baptist", "methodist", "calvinist", "adventist", "taoist", "marxist", "leninist", "maoist",
    "trotskyist", "zionist", "islamist", "atheist", "theist", "deist", "humanist", "secularist", "socialist", "communist",
    "anarchist", "fascist", "nationalist", "unionist", "loyalist", "royalist", "federalist", "feminist", "pacifist",
    "environmentalist", "activist", "racist", "sexist", "elitist", "populist", "modernist", "realist", "idealist",
    "optimist", "pessimist", "perfectionist", "minimalist", "purist", "pragmatist", "rationalist", "generalist",
    "hobbyist", "finalist", "semifinalist", "tourist", "cyclist", "motorist", "futurist", "extremist", "conformist",
    "nonconformist", "individualist", "traditionalist", "moralist", "alarmist", "opportunist", "egotist", "narcissist",
    "chauvinist", "separatist", "terrorist", "nudist",
    # What someone plays, or was picked for or won, as a hobby or an honour: "As a pianist, I practise every day", "I was a
    # panelist at the robotics summit" (#421).
    "musician", "pianist", "guitarist", "violinist", "cellist", "bassist", "flautist", "harpist", "organist",
    "percussionist", "vocalist", "soloist", "panelist", "panellist", "medalist", "medallist", "motorcyclist", "bicyclist",
}
# Ranks that open a title written in lowercase as readily as in capitals. "Lead" is one too, unless a verb: "to lead".
RANKS = ("senior", "staff", "principal", "distinguished", "chief", "junior", "associate", "executive", "sr", "jr", "lead")
LEAD_AS_VERB = {"to", "will", "would", "can", "could", "i", "we", "and", "or", "help", "helped", "helps", "may", "might"}
# Short forms read as the words they stand for, so "Sr. Principal" is "Senior Principal" and "Dir. of Engineering" is
# "Director of Engineering". "Leader" is read as "lead", which it means in a title: "team leader" is "team lead" (#386).
TITLE_ABBREVIATIONS = {"sr": "senior", "snr": "senior", "jr": "junior", "mgr": "manager", "mngr": "manager",
                       "dir": "director", "asst": "assistant", "assoc": "associate", "exec": "executive",
                       "pres": "president", "engr": "engineer", "prin": "principal", "leader": "lead"}
_WORD = r"[\w'’+]+"
TITLE_RUN = re.compile(r"[A-Z][\w'’+]*(?:[ \t]+(?:(?:of|for)[ \t]+)?[A-Z][\w'’+]*)*")
RANKED = re.compile(rf"\b(?:{'|'.join(RANKS)})\b(?:[ \t]+{_WORD}){{1,5}}", re.I)
# A level written after a title is part of it: "Principal Firmware Engineer III" isn't a title the record holds as
# "Principal Firmware Engineer" (#286). "I" alone is left out, since "As Senior Engineer I wrote" is a pronoun.
LEVEL = re.compile(r"(?:II|III|IV|V|VI|VII|VIII|IX)[.,;:!?)]*")
# Words that can open a run of capitals without being part of the title in it: "As Principal ...", "Served as ...",
# "Alongside Product Managers", "Never VP of Engineering" (#376).
TITLE_LEADS = {
    "dear", "as", "a", "an", "the", "my", "our", "former", "formerly", "now", "then", "while", "when", "also",
    "previously", "currently", "most", "recently", "i", "at", "in", "on", "with", "by", "from", "promoted", "served",
    "worked", "became", "named", "was", "joined", "to", "hi", "hello", "ex", "alongside", "beside", "behind", "under",
    "against", "about", "toward", "towards", "via", "per", "between", "for", "of", "without", "within", "among",
    "across", "over", "through", "during", "after", "before", "since", "until", "rather", "than", "not", "never", "no",
}
# In a draft a title is a claim unless the line plainly gives it to someone else (#318, _reading below). "Your Staff
# Engineers" is the reader's. After a determiner it turns on the word before: "reported to their VP" gives it to someone
# else, while "became their VP", "named me its VP" and "also the VP" claim it.
OTHERS = {"your", "their", "its", "his", "her"}
DETERMINERS = OTHERS | {"the", "a", "an", "our", "my"}
# Words before a title, or before "the" or "their" in front of one, that make it the candidate's.
CLAIM_CUES = {"as", "was", "were", "is", "am", "are", "be", "been", "being", "became", "become", "becomes", "becoming",
              "named", "appointed", "elected", "made", "remained", "remain", "remains", "stayed", "stay", "titled",
              "designated", "me", "myself", "still", "again", "also", "then", "later", "now", "formerly", "previously",
              "eventually", "finally", "first", "once", "currently", "since", "soon"}
# Verbs that move someone into a title: "rose to the VP role", "promoted from Senior Engineer", "grew into the role".
MOVES = {"promoted", "rose", "risen", "rise", "rising", "moved", "move", "moving", "stepped", "step", "stepping",
         "advanced", "elevated", "progressed", "grew", "grown", "transitioned", "returned", "upgraded", "graduated",
         "switched", "changed", "went", "came", "got", "climbed", "bumped", "reclassified", "leveled", "levelled",
         "raised", "hired", "recruited", "selected", "chosen", "tapped", "picked", "slated", "brought"}
# Words that can stand between a moving verb and "to": "moved up to", "stepped back into".
MOVE_PARTICLES = {"up", "back", "on", "over", "out", "across", "directly", "quickly", "eventually", "later"}
# In the sources, a title is the candidate's only where a line plainly says they held it (_owned, below). Words before
# a title that claim it there: "I was Staff Engineer", "Became Staff Engineer".
OWN_CUES = {"was", "is", "became", "become", "named", "been", "am", "appointed", "elected", "made", "remained", "stayed",
            "titled", "designated"}
# Words that can stand between the start of a clause and a cue without naming anyone else.
OWN_FILLERS = {"later", "then", "eventually", "soon", "also", "subsequently", "since", "was", "been", "have", "had",
               "has", "got", "get", "being", "now", "once", "first", "finally", "officially", "formally", "quickly"}
FIRST_PERSON = {"i", "i've", "i'd", "i'm"}
# Words that open a clause about someone named before them: "Lin, whom I hired, was named ...".
RELATIVES = {"who", "whom", "whose", "which", "that"}
# Words before "I" that leave it the subject of what follows: "In 2022 I became", "After the reorganization, I was".
BEFORE_I = {"and", "then", "so", "when", "after", "once", "until", "since", "before", "while", "because", "but",
            "eventually", "later", "soon", "finally", "there"}
# Words of a date that can open a clause before its cue: "In March 2020 became ...".
DATE_WORDS = {"in", "on", "by", "since", "from", "during", "after", "around", "circa", "early", "late", "mid", "the",
              "of", "until", "spring", "summer", "fall", "autumn", "winter"}
# "Held the title of Acting Firmware Director": verbs that hold a title named after "the title of".
HOLDS = {"held", "had", "hold", "holds", "holding", "given", "granted", "earned", "took", "assumed", "received",
         "carried", "got", "gained", "bore", "promoted"}
# "My official title at Northbridge was ...": words that may stand between "my" and the title it names.
MY_TITLE = {"official", "current", "last", "final", "first", "new", "formal", "actual", "job", "previous", "former",
            "own", "working"}
TITLE_NOUNS = {"title", "role", "position", "rank", "level", "job"}
# Words that can open a clause before its title without changing whose title it is: "Formerly Staff Engineer".
OWN_LEADS = {"former", "formerly", "previously", "currently", "now", "then", "also", "later", "most", "recently",
             "eventually", "finally", "first", "ex"}
# Words after "Title," that make what follows an aside about whoever holds it.
APPOSITION = {"my", "our", "his", "her", "their", "its", "the", "a", "an", "who", "whom", "whose", "which", "that"}
# Words in a label before a colon that say the line is about someone else: "Mentor: Distinguished Engineer Lin".
PEOPLE_LABELS = {"mentor", "mentee", "reference", "referee", "sponsor", "boss", "contact", "interviewer", "panel",
                 "colleague", "peer", "skip", "partner", "client", "customer", "stakeholder", "approver", "reviewer",
                 "recommender", "advisor", "adviser", "coach", "reported", "report", "under", "by", "with", "to"}
# Words ending in -ed that describe the candidate in a fact bank's own lines: "Software lead focused on launches".
SAID_OF_SELF = {"focused", "skilled", "experienced", "based", "specialized", "specialised", "dedicated", "versed",
                "certified", "trained", "located", "seasoned", "accomplished", "credited"}
# Where a clause ends, so a title opening the next one opens it: "Shipped 3 launches. Staff Engineer on each."
CLAUSE_END = re.compile(r"[.;:!?(|·•]$|^[–—-]$")
# Titles a resume or letter names without claiming them.
ORDINARY_TITLES = (("hiring", "manager"), ("hiring", "team"), ("recruiting", "manager"))
# A line shaped like a role heading, "Title | place | dates", printed as plain or bold text instead of as a heading.
# Its parts may be set apart by any of | · • , — / ; : a tab, brackets, "at", or a dash with spaces round it, in any
# order: "Title, Employer, Aug 2012 – Jun 2017", "Employer, Title", "Title at Employer (Aug 2012 to Jun 2017)" (#312).
ROLE_LINE = re.compile(r"^[^#@|][^|]*\|[^|]*\|.*\b(?:19|20)\d\d\b")
ROLE_FIELD_BREAK = re.compile(r"\s*(?:[|·•,—/;:()\t]|\s[–‐‑-]\s|\s(?:at|@)\s)\s*")
# Dashes and bars written with other characters, read as the usual ones: the figure dash, the minus sign, the
# horizontal bar and the full-width bar.
ROLE_CHARACTERS = str.maketrans({"\u2012": "–", "\u2212": "–", "\u2015": "–", "\uff5c": "|"})
# The dash of a date range, "Aug 2012 – Jun 2017", which joins its two ends rather than setting parts apart, and the
# words that do the same: "Aug 2012 to Jun 2017".
_RANGE_END = r"(?=(?:[A-Za-z]{3,9}\.?\s+)?\d{4}\b|present\b|now\b|current\b|today\b)"
RANGE_DASH = re.compile(rf"(?<=\d{{4}})\s*[–—‐‑-]\s*{_RANGE_END}", re.I)
RANGE_WORD = re.compile(rf"(?<=\d{{4}})\s+(?:to|through|thru|until|till)\s+{_RANGE_END}", re.I)
# A month written out, read as its first three letters, so "January 2023" is the record's "Jan 2023".
MONTH_WORD = re.compile(rf"\b({_MONTH})(?=\s+(?:19|20)\d\d\b)", re.I)
_YEAR = r"(?:19|20)\d\d"
DATE_FIELD = re.compile(rf"(?:{_MONTH}\s+)?{_YEAR}(?:–(?:(?:{_MONTH}\s+)?{_YEAR}|present|now|current|today))?", re.I)
# Words a name of a place or employer may hold in lowercase: "University of Wisconsin", "Smith & Sons".
NAME_JOINERS = {"of", "and", "&", "the", "for", "de", "la", "du", "von", "van", "upon", "on"}
# Capitalized words a resume or letter uses anyway, which name no skill.
ORDINARY_CAPS = CALENDAR_WORDS | {
    "i", "dear", "sincerely", "hiring", "manager", "team", "summary",
    "experience", "skills", "education", "patent", "patents", "certifications", "core", "selected", "scope",
    "leadership", "ai", "us", "u.s", "ml", "and", "the", "of",
}


def source_body(name: str, text: str) -> str:
    """What a source states, as the assay reads it (assay.factbank.source_body), without its "Confirmed lines": a line
    you confirmed lets that one line of a draft through and approves nothing else (#417)."""
    return _source_body(name, confirmations.without(text))


def confirmed_lines(cfg: dict[str, Any], facts: str | None = None) -> frozenset[str]:
    """The lines the fact bank lists under "Confirmed lines", as they're compared, when it's an approved source. `facts`
    is its text when the caller has read it already."""
    if FACTS_FILE not in cfg["guard"]["approved_sources"]:
        return frozenset()
    return confirmations.keys(_source_text(FACTS_FILE) if facts is None else facts)


# What a confirmed line is read as by the checks it skips: a row with nothing on it, so every other row stays where it was.
UNCONFIRMED = " "


def _unconfirmed(text: str, confirmed: frozenset[str], kind: str = "resume") -> str:
    """A draft as written with each line you confirmed as honest blanked, for the checks a confirmation covers: titles
    and roles. Notes come out first, as they do when it prints, so a line split by one is read whole. `kind` is the
    document's, "resume" or "letter": a line confirmed with a place counts only where it sits (#433)."""
    if not confirmed:
        return text
    rows = COMMENT.sub("", text).split("\n")
    where = confirmations.places("\n".join(rows), kind)
    return "\n".join(UNCONFIRMED if confirmations.covers(confirmed, confirmations.key(row), where[at]) else row
                     for at, row in enumerate(rows))


def unguarded_terms(facts: str, forbidden: list[str], own_name: str = "") -> list[str]:
    """Capitalized terms under "Do not use" in a fact bank that no pattern in [guard] forbidden matches. See
    `assay.names.unguarded_terms`."""
    return _unguarded_terms(facts, forbidden, own_name, ORDINARY_CAPS)


def unenforced_claims(cfg: dict[str, Any], read: Callable[[str], str] | None = None) -> list[tuple[str, str]]:
    """Lines your approved sources list under "Unsupported" that no pattern under [guard] unsupported matches, each as
    (line, the file that lists it).

    The assay blocks an unsupported claim by pattern alone, so a line with no pattern is a rule nothing enforces: a
    draft can make the claim and pass. A pattern about a percentage needs one to match, so each line is also tried
    with a percentage on either side. `read` gives a source's text, for a draft of one that isn't saved yet."""
    guard = cfg.get("guard", {})
    patterns = []
    for pattern in guard.get("unsupported", []):
        try:
            patterns.append(re.compile(pattern, re.I))
        except re.error:
            pass  # `doctor` names a pattern that won't compile. It matches nothing here.
    loose: list[tuple[str, str]] = []
    for rel in dict.fromkeys(guard.get("approved_sources", [])):
        for line in unsupported_claims((read or _source_text)(rel)):
            if not any(mentions(pattern, text) for pattern in patterns for text in (line, f"50% {line} 50%")):
                loose.append((line, rel))
    return loose


@contextmanager
def judged_in(root: Path) -> Iterator[None]:
    """Checks made inside this read their sources from `root` rather than the workspace in use, as a draft of the
    example's is judged against the example's own fact bank whichever workspace is set."""
    global ROOT
    was, ROOT = ROOT, root
    try:
        yield
    finally:
        ROOT = was


def _source_text(rel: str) -> str:
    """An approved source's text, "" when it isn't there. One that can't be read raises store.UnreadableFile."""
    return source_text(ROOT / rel)


def listed_terms(cfg: dict[str, Any], read: Callable[[str], str] | None = None) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    """The names your approved sources list under "Do not use" that no pattern under [guard] forbidden blocks.

    The assay blocks each of these by name, as if forbidden had a pattern for it, so a name is written once, in the
    fact bank. The first list holds those, as (term, pattern, the file that lists it). The second holds the ones it
    can't block that way, as (term, file): names your sources also use as fact, such as an employer named in a line
    about its customers, which blocking would fail every draft over. `read` gives a source's text, for a draft of one
    that isn't saved yet."""
    guard = cfg.get("guard", {})
    forbidden = list(guard.get("forbidden", []))
    own_name = str(cfg.get("candidate", {}).get("name", ""))
    texts = {rel: (read or _source_text)(rel) for rel in dict.fromkeys(guard.get("approved_sources", []))}
    stated = "\n".join(source_body(rel, text) for rel, text in texts.items())
    blocked: list[tuple[str, str, str]] = []
    shared: list[tuple[str, str]] = []
    seen: set[str] = set()
    for rel, text in texts.items():
        for term in unguarded_terms(text, forbidden, own_name):
            if term.lower() in seen:
                continue
            seen.add(term.lower())
            pattern = term_pattern(term)
            if re.search(pattern, stated, re.I):
                shared.append((term, rel))
            else:
                blocked.append((term, pattern, rel))
    return blocked, shared


def blocked_patterns(cfg: dict[str, Any], read: Callable[[str], str] | None = None) -> list[tuple[str, str]]:
    """Every pattern a draft must not match, each with where it comes from: "" for forbidden under [guard], or the
    file whose "Do not use" section names it."""
    return ([(run_on(pattern, flexible(pattern)), "") for pattern in cfg.get("guard", {}).get("forbidden", [])]
            + [(listed_name(term) if PLAIN_NAME.fullmatch(term) else run_on(pattern, widen(pattern)), rel)
               for term, pattern, rel in listed_terms(cfg, read)[0]])


# A pattern that's a name and nothing more: plain words, or what term_pattern() writes for them, as in "\bhives?\b" or
# "\bSky[\s-]?Lift\b". Any other regular expression is taken as written.
NAME_PATTERN = re.compile(r"(?P<edge>\\b)?[A-Za-z0-9]+(?:(?: |\[\\s-\]\?)[A-Za-z0-9]+)*?(?P<plural>s\?)?(?(edge)\\b)")


def run_on(pattern: str, written: str) -> str:
    """`written`, the pattern a draft is searched with for `pattern`, also matching the name run into a number or an
    underscore: "SkyLift900", "Bluebird2", "bluebird_v2", "my_bluebird". A digit is part of a word to a regular
    expression, so \\b misses these, and the name was only a term to approve (#482). What follows the name is part of the
    match, so none of it is judged again. A name that ends in a digit isn't one with more digits after it: "Falcon90"
    isn't Falcon9. The assay's own names.flexible() should do this upstream."""
    name = NAME_PATTERN.fullmatch(pattern)
    if name is None or not (written.startswith(r"\b") and written.endswith(r"\b")):
        return written
    bare = pattern.replace(r"\b", "").removesuffix("s?" if name.group("plural") else "")
    start = r"(?<![^\W\d_])" if bare[0].isalpha() else r"\b"
    joined = "_" if bare[-1].isdigit() else r"[\d_]"
    return start + written[2:-2] + rf"(?:{joined}\w*|\b)"


# Words of their own that a space can split a one-word name into, as "her on" splits Heron, "not able" and "no table"
# Notable, and "at las" Atlas (#464).
SPLIT_WORDS = {"a", "an", "the", "i", "me", "my", "we", "us", "our", "you", "he", "him", "his", "she", "her", "it", "its",
               "they", "them", "at", "on", "in", "to", "of", "for", "by", "with", "up", "as", "or", "and", "but", "nor",
               "so", "if", "no", "not", "is", "am", "are", "was", "be", "do", "has", "had", "can", "this", "that", "than",
               "then", "all", "any", "off", "out"}
# What joins a name's letters other than a space.
TIGHT_JOIN = JOIN.replace(r"\s", "")


def listed_name(term: str) -> str:
    """The pattern for a one-word name listed under "Do not use", as `flexible` writes it: in any case, as a plural,
    with digits for letters and split anywhere by what can join a name, but by a space only where neither side is a
    word of its own, so "night jar" is Nightjar while "her on" isn't Heron (#464), and run into a number (#482)."""
    lower = term.lower()
    body = respelled(term[0], True) + "".join(
        (JOIN if lower[:at] not in SPLIT_WORDS and lower[at:] not in SPLIT_WORDS else TIGHT_JOIN) + respelled(letter, False)
        for at, letter in enumerate(term[1:], start=1))
    return run_on(term, rf"\b{body}{'s?' if term[-1].isalpha() and term[-1].lower() != 's' else ''}\b")


def with_listed(guard: dict[str, Any], cfg: dict[str, Any], read: Callable[[str], str] | None = None) -> dict[str, Any]:
    """[guard] with a pattern added to forbidden for each name listed under "Do not use", as the assay reads it."""
    return {**guard, "forbidden": [pattern for pattern, _where in blocked_patterns({**cfg, "guard": guard}, read)]}


def missing_sources(cfg: dict[str, Any]) -> list[str]:
    """Approved sources named in search.toml that aren't in the workspace. A copied example config names the example's
    own applications, so a new workspace has these until its owner points them at their own files."""
    return [rel for rel in cfg["guard"]["approved_sources"] if not (ROOT / rel).exists()]


def _decode(raw: bytes) -> str:
    """Bytes as `read_text(encoding="utf-8")` would give them, line endings made \\n, so text and hash come from one read."""
    return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _read_sources(cfg: dict[str, Any]) -> str:
    return _sealed_sources(cfg)[0]


# Where the fact lines of a sealed AI usage review are recorded among the sources a pass was judged against, when it
# was judged with them.
AI_REVIEW_KEY = f"{aiusage.FOLDER}/{aiusage.REVIEW}"


def review_called_for(title: str, posting: str) -> bool:
    """Whether a job's title or posting asks for AI skills, so the AI usage review's fact lines count as a source for its
    drafts and are offered to the runs that write them. The terms are aiusage.AI_TERMS, and only they are matched."""
    return aiusage.called_for(f"{title}\n{posting}")


def _sealed_sources(cfg: dict[str, Any], confirmed: set[str] | None = None,
                    ai: bool = False) -> tuple[str, str | None, dict[str, str]]:
    """The approved sources' text, the heading source's text (None when it's missing), and a hash of the very bytes
    each was read from, keyed as source_fingerprints() keys them. One read of each file serves all three, so a source
    saved while a check runs can't be recorded as the version the draft was judged against. `confirmed`, when given,
    gains the lines the fact bank confirms, from that same read.

    `ai` says the document is one that calls for the AI usage review, as review_called_for() decides: then the visible
    fact lines of a sealed review join the sources by themselves, under AI_REVIEW_KEY in the hashes, with no entry in
    approved_sources. A review that's broken, out of date or missing, and a line you've hid, add nothing.

    A source that's there and can't be read raises store.UnreadableFile, never counts as an empty one (#838). So does a rule
    under [guard] that's gone or can't be read."""
    refuse_guard(cfg)
    guard = cfg["guard"]
    raw: dict[str, bytes | None] = {}
    for rel in dict.fromkeys([*guard["approved_sources"], guard["heading_source"]]):
        raw[rel] = source_bytes(ROOT / rel)
    texts: dict[str, str] = {}
    for rel, data in raw.items():
        try:
            texts[rel] = refuse_nuls(ROOT / rel, _decode(data or b""))
        except UnicodeDecodeError as err:
            raise unreadable(ROOT / rel, err) from None
    parts = [source_body(rel, texts[rel]) for rel in guard["approved_sources"] if raw[rel] is not None]
    heading = raw[guard["heading_source"]]
    prints = {rel: seal.digest(data) if data is not None else "missing" for rel, data in raw.items()}
    prints[GUARD_KEY] = seal.value_digest(guard)
    prints[CHECKER_KEY] = CHECKER_VERSION
    if ai:
        items = aiusage.fact_items(cfg, ROOT)
        if items:
            parts.append(aiusage.source_text(items))
            prints[AI_REVIEW_KEY] = aiusage.lines_digest(items)
    if confirmed is not None:
        confirmed.update(confirmed_lines(cfg, texts.get(FACTS_FILE, "")))
    record = confirmations.without(texts[guard["heading_source"]]) if heading is not None else None
    return "\n".join(parts), record, prints


def saved_posting(folder: Path) -> str:
    """The posting text from a folder's posting.md, without the header `pyrite folder` puts on it. A character
    saved in another encoding is read as a mark, since the rest is still the posting's."""
    try:
        text = (folder / POSTING_FILE).read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    return text.replace("\r\n", "\n").replace("\r", "\n").partition("- **Saved:**")[2].partition("\n")[2].strip()


def posting_text(job: Any, folder: Path) -> str:
    """The text a job's draft is written to: the job's own, or the copy in its folder when it has none. What a posting lets a
    draft say, a requisition number or the AI usage review's lines, is read from this alone."""
    return job["description"] or saved_posting(folder)


def written_from(job: Any, folder: Path) -> str:
    """posting.md, the posting the draft was written from, where the job's text says something else now, or "". A draft is held
    to it as well, and it only ever adds to what's blocked: a skill copied from it is still copied once the job's text has lost
    the line (#782). So is what posting.md said before a new draft was written, until a draft passes (POSTING_BEFORE)."""
    try:
        return _held_to(folder, saved_posting(folder), job["description"] or "")
    except OSError:
        return ""  # Which check_application blocks for.


def posting_before(folder: Path) -> str:
    """What POSTING_BEFORE keeps, or "" where there's none."""
    try:
        return (folder / POSTING_BEFORE).read_text(encoding="utf-8", errors="replace").strip()
    except FileNotFoundError:
        return ""


def _held_to(folder: Path, saved: str, now: str) -> str:
    before = posting_before(folder)
    return "\n\n".join(said for said in (_said_apart(saved, now), before if before.split() not in (saved.split(), now.split()) else "") if said)


def _said_apart(saved: str, now: str) -> str:
    return saved if now and saved.split() != now.split() else ""


def _pages(pdf: Path) -> int | None:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True, timeout=60,
                             creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        # Without poppler, count page objects. A PDF that hides them in compressed streams reads as unknown, not as zero pages.
        try:
            return len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())) or None
        except OSError:
            return None
    match = re.search(r"Pages:\s+(\d+)", out)
    return int(match.group(1)) if match else None


def _clean_markup(line: str) -> str:
    return re.sub(r"^(#{1,4} |@ |~ |- )", "", line).replace("**", "")


# Short forms of a job's title or a licence that aren't among the role nouns, so the title check doesn't read them. Only a
# list of skills needs these, where a licence stands as a tool does: anywhere else _things_used() asks what was done with it.
_TITLE_SHORT_FORMS = {"PM", "TPM", "EM", "GM", "PO", "TL", "SRE", "SDET", "SDE", "SE", "BA", "RN", "NP", "PA", "MD", "PI",
                      "PE", "PMP", "CPA", "EMT", "LPN", "CNA", "MBA", "DBA", "SME", "CSM", "AE", "SDR", "BDR"}
# What shows a short form in capitals is a thing used, not a person, a title or a licence (#860). A closed list, so what
# isn't known to be one stays in the number on record. The verbs are ones nobody does to a person: "tested", "used",
# "trained", "assembled" and "deployed" aren't here.
_SHORT_FORM = r"(?P<form>[A-Z0-9]*[A-Z][A-Z0-9]+)s?"
_MADE = re.compile(r"\b(?:re)?(?:program(?:med|ming)|wir(?:ed|ing)|buil(?:t|ding)|(?:wrote|writing|written)|cod(?:ed|ing)|design(?:ed|ing)"
                   r"|install(?:ed|ing)|configur(?:ed|ing)|commission(?:ed|ing)|solder(?:ed|ing)|fabricat(?:ed|ing)"
                   r"|debug(?:ged|ging)|calibrat(?:ed|ing)|(?:proto)typ(?:ed|ing)|flash(?:ed|ing)|automat(?:ed|ing)|implement(?:ed|ing)"
                   r"|(?:fine-)?tun(?:ed|ing)|simulat(?:ed|ing)|operat(?:ed|ing)|repair(?:ed|ing)|machin(?:ed|ing)|refactor(?:ed|ing)"
                   r"|engineer(?:ed|ing)|pars(?:ed|ing)|la(?:id|ying)[ ]out)(?:[ ]|,[ ])", re.I)
_NOT_DONE = re.compile(r"(?:\b(?:never|not|no|nor|without|cannot)|n['’]t)\b[^.;]*$", re.I)
_JOINS = r"a|an|the|and|or|nor|for|of|to|in|on|at|by|with|from|as|that|which|who|our|my|your|his|her|its|their|while|when|where"
# One thing in a row of them, up to two words before it ("a Python API"), and what may follow where it's the thing itself:
# not "PE stamped drawings", "BDR team" or "the CPE signed it".
_ONE_MADE = re.compile(rf"(?:(?:an?|\d+)[ ])?(?:(?!(?:{_JOINS})[ ]|[a-z'’-]{{1,30}}s[ ])[\w+#./-]{{1,30}}[ ]){{0,2}}{_SHORT_FORM}(?!\w)"
                       r"(?=[ ]*(?:$|[.,;:!?()/]|-(?:based|controlled|powered|enabled|batched)\b)"
                       r"|[ ](?:for|on|in|at|with|to|from|and|or|that|which|across|under|by|over|using|per|so|behind|inside|through"
                       r"|via|within|against|between|then|while|when)\b)")
_AND_ANOTHER = re.compile(r",?[ ](?:and|or)[ ]|,[ ]|/")
# A thing used by the word it's joined to or stands before, wherever that is.
_PART_OF_A_THING = re.compile(rf"(?<![\w-]){_SHORT_FORM}(?:-(?:based|controlled|powered|batched)\b|[ ](?:ladder|logic|firmware|code"
                              r"|wiring|layouts?|schematics?|circuits?|endpoints?|drivers?|cabinets?|hardware|inference|kernels?|clusters?)\b)")
_SKILLS = r"(?:skills?|tools?|tooling|technolog(?:y|ies)|languages?|software|hardware|firmware|equipment|platforms?|controls|frameworks?)"
_SKILLS_LABEL = re.compile(rf"\W{{0,6}}(?:[\w&,/-]{{1,30}}[ ]){{0,4}}{_SKILLS}(?:[ ](?:and|&)[ ]\w{{1,30}})?[*_ ]{{0,3}}:[*_ ]{{0,3}}", re.I)
_SKILLS_HEADING = re.compile(rf"#+[ ].{{0,60}}\b{_SKILLS}\b", re.I)
_LISTED = re.compile(rf"\W*{_SHORT_FORM}(?:[ ]\([^)]*\)?)?\W*")


def _in_another_number(word: str) -> str:
    """A short form in capitals as a plural, "PLCs" for "PLC", or the other way, or "" for any other word (#860). Only as
    written: "GPS" is no plural of "GP", and a plain word's other form may name another thing, as "Rails" does. A title's
    has none: "one of two VPs" may claim what "reported to the VP" doesn't."""
    letters = word[:-1] if word.endswith("s") else word
    if not letters.isupper() or len(letters) < 2 or letters in _TITLE_SHORT_FORMS or _role_word(letters):
        return ""
    return letters if word.endswith("s") else f"{word}s"


@functools.lru_cache(maxsize=16)
def _things_used(sources: str) -> frozenset[str]:
    """The short forms in capitals the sources hold as a thing used, each in the singular: made or worked on ("programmed
    a PLC"), joined to a word only a thing takes ("PLC-based", "PLC ladder logic"), or an item in a list of skills. "Reported
    to the PE" holds a person, so "one of two PEs" stays blocked."""
    found: set[str] = set()
    skills = False
    for line in sources.splitlines():
        if line.startswith("#"):
            skills = bool(_SKILLS_HEADING.match(line))
            continue
        found.update(part["form"] for part in _PART_OF_A_THING.finditer(line))
        label = _SKILLS_LABEL.match(line)
        if label or (skills and ":" not in line):
            found.update(item["form"] for one in re.split(r"[,;·|/]", line[label.end() if label else 0:]) if (item := _LISTED.fullmatch(one)))
        read = 0
        for verb in _MADE.finditer(line):
            if verb.start() < read or _NOT_DONE.search(line, max(0, verb.start() - 60), verb.start()):
                continue
            at: int | None = verb.end()
            if line.startswith(("the ", "our ", "my "), at):
                at = line.index(" ", at) + 1
            while at is not None and (one := _ONE_MADE.match(line, at)):
                found.add(one["form"])
                read = one.end()
                more = _AND_ANOTHER.match(line, read)
                at = more.end() if more else None
    return frozenset(found)


@functools.lru_cache(maxsize=16)
def _sources_words(sources: str) -> frozenset[str]:
    """The sources' vocabulary(), in lowercase, with each short form they hold as a thing used (_things_used) in its other
    number, as a draft would write it, "PLCs" (_in_another_number)."""
    used = _things_used(sources)
    written = {part for word in WORD.findall(sources) for part in re.split(r"[-/]", word)}
    return frozenset(vocabulary(sources) | {form for word in written
                                            if word.removesuffix("s") in used and (form := _in_another_number(word))})


def _words_on_record(cfg: dict[str, Any], sources: str, unsupported: str,
                     blocked: list[tuple[str, str]] | None = None) -> set[str]:
    """The words a draft may use capitalized: _sources_words(), less the other number of a term that "Do not use",
    "Unsupported" or [guard] names in either. `unsupported` is unsupported_text(), `blocked` blocked_patterns()."""
    patterns = [pattern for pattern, _where in (blocked_patterns(cfg) if blocked is None else blocked)]
    return set(_words_left(sources, unsupported, (*patterns, *cfg["guard"].get("unsupported", []))))


@functools.lru_cache(maxsize=16)
def _words_left(sources: str, unsupported: str, patterns: tuple[str, ...]) -> frozenset[str]:
    named = {word.lower() for word in WORD.findall(unsupported)}

    def refused(form: str, other: str) -> bool:
        return any(said.lower() in named or any(re.search(pattern, said, re.I) for pattern in patterns) for said in (form, other))
    return frozenset(word for word in _sources_words(sources)
                     if not (other := _in_another_number(word)) or not refused(word, other))


def _on_record(term: str, known: set[str]) -> bool:
    """Whether a term as written is one of _words_on_record() in another number, or a compound of words they hold."""
    parts = [part.strip("+") for part in re.split(r"[-/]", term) if part.strip("+")]
    return any(part in known for part in parts) and all(part in known or part.lower() in known for part in parts)


def _novel_terms(text: str, vocab: set[str], allowed: set[str]) -> list[str]:
    """Capitalized terms that no approved source has ever used: likely invented skills."""
    known = vocab | allowed | ORDINARY_CAPS
    return [term for term in novel_terms(text, known, TITLE_WORDS) if not _on_record(term, known)]


def known_terms(cfg: dict[str, Any]) -> set[str]:
    """The words a resume may use capitalized: the approved sources' and the ordinary ones."""
    return (_words_on_record(cfg, _read_sources(cfg), unsupported_text(cfg))
            | {w.lower() for w in cfg["guard"].get("ordinary_words", [])} | ORDINARY_CAPS)


def still_blocked(term: str, known: set[str]) -> bool:
    """Whether a term a resume was blocked for would still be blocked, given known_terms()."""
    return not (known_term(term.lower().strip("+"), known) or _on_record(term, known))


def _borrowed_terms(text: str, posting: str, vocab: set[str], allowed: set[str], already: list[str]) -> list[str]:
    """Posting terms the draft uses capitalized, where the capitals check alone can't tell a name from a verb."""
    known = vocab | allowed | ORDINARY_CAPS
    return [term for term in borrowed_terms(text, posting, known, already) if not _on_record(term, known)]


# Words a form's question may capitalize that name nothing: its choices, how it opens, and what it stresses.
_FORM_WORDS = employer_forms.ORDINARY | {
    "yes", "no", "y", "n", "na", "have", "has", "do", "does", "did", "are", "is", "was", "were", "can", "could", "will", "would",
    "should", "tell", "describe", "explain", "please", "select", "ever", "never", "not", "or", "must", "only", "least", "required",
    "minimum", "optional", "english"}
# Capitalized past the start of a sentence, these say the question is in capitals or title case, so its capitals name nothing.
_IN_TITLE_CASE = {"you", "your", "with", "of", "used", "experience"}


class Asked(NamedTuple):
    """What an application's question names, by the reading a draft's own terms get."""
    names: list[str]  # Every name no source has, those side by side as one.
    tools: list[str]  # Those of them the posting names too.
    ruled_out: list[str]  # What it asks about that your facts rule out.
    known: bool  # Whether it also names something your sources have.


def names_asked(question: str, cfg: dict[str, Any], sources: str, company: str, title: str, posting: str, places: str,
                written_from: str = "") -> Asked:
    """The names in an application's question. The employer's, the job's whole title and its own towns are never among
    them (#744, #872). In a question all in one case or in title case, a name is only what the posting shows to be one, as it
    is now or as the draft was written from it (written_from())."""
    question, company, title = (matchable(part) for part in (question, company, title))
    postings = [matchable(said) for said in (posting, written_from) if said]
    text = _place_pattern(matchable(places)).sub(" ", _set_aside_title(set_aside(question, company), title, "answer"))
    patterns = [*(pattern for pattern, _ in blocked_patterns(cfg)), *cfg["guard"].get("unsupported", [])]
    ruled_out = list(dict.fromkeys(match.group(0) for pattern in patterns if (match := _first_mention(pattern, text)) and match.group(0).strip()))
    for said in ruled_out:  # check_text() reads these in any case, and lets a plain denial of one by.
        text = text.replace(said, " ")
    text = _clean_markup(NUMBER.sub(" ", PLACEHOLDER.sub(" ", text)).strip()).replace("/", " / ")  # Each of "Python/C++" is asked about.
    vocab = _words_on_record(cfg, _sources_text(sources), unsupported_text(cfg))
    allowed = {word.lower() for word in cfg["guard"].get("ordinary_words", [])} | _FORM_WORDS | vocabulary(company)
    found = [*_novel_terms(text, vocab, allowed), *(term for said in postings for term in _borrowed_terms(text, said, vocab, allowed, []))]
    if text[1:].islower() or any(word[0].isupper() and word.lower() in _IN_TITLE_CASE
                                 for sentence in _sentences(text) for word in WORD.findall(sentence)[1:]):
        capitals = WORD.sub(lambda match: match.group(0)[0].upper() + match.group(0)[1:], text)
        shown = {word.lower() for said in postings for word in _borrowed_terms(capitals, said, vocab, allowed, [])}
        return Asked(list(dict.fromkeys(word for word in WORD.findall(text) if word.lower() in shown)), [], ruled_out, False)
    names: list[str] = []
    end = -1
    for match in WORD.finditer(text):
        if match.group(0) in found:
            beside = end >= 0 and text[end:match.start()] == " "
            names[-1:] = [f"{names[-1]} {match.group(0)}"] if beside else [*names[-1:], match.group(0)]
            end = match.end()
    in_posting = {name for said in postings for name in named_terms(said)}
    tools = [name for name in dict.fromkeys(names) if any(word.lower().strip("+") in in_posting for word in WORD.findall(name))]
    return Asked(list(dict.fromkeys(names)), tools, ruled_out, names_yours(text, cfg, sources))


def names_yours(text: str, cfg: dict[str, Any], sources: str) -> bool:
    """Whether a text names something your sources have: a capitalized word of theirs past the start of a sentence, or
    "LLMs" where they have "LLM"."""
    vocab = _words_on_record(cfg, _sources_text(sources), unsupported_text(cfg))
    return any(known_term(word.lower().strip("+"), vocab) or _on_record(word, vocab) or _in_another_number(word).lower() in vocab
               for word in novel_terms(text, {*_FORM_WORDS, *ORDINARY_CAPS}))


_COUNTRY = r"United\s+States(?:\s+of\s+America)?|USA"
PLACES_READ = 40  # As many towns as are read of one location, a board's own text.
# The only clauses a place is let by in: ones that say you live there or near it, are moving or travelling there, or can be
# there. Each is read whole, from where it opens to where it ends, and anything else, "I ran a plant in Duluth", "I am
# licensed in Minnesota", "I program in Ada", is a claim held to your sources. So a wording that's missed here is only judged.
_FAR = (r"(?:(?:about|around|roughly|just|only|under|less\s+than|within|over)\s+)*(?:(?:an?|one|two|three|half\s+an|\d{1,3})\s+(?:(?:short|easy)\s+)?)"
        r"(?:hours?|minutes?|mins?|miles?|blocks?|drive|commute|train\s+ride|bus\s+ride)(?:['’]s?)?(?:\s+(?:drive|commute|ride|north|south|east|west))?\s+"
        r"(?:from|of|outside|away\s+from)")
_CLOSE = (rf"(?:{_FAR}|(?:right\s+|just\s+)?(?:near|outside|close\s+to|not\s+far\s+from|within\s+(?:easy\s+)?(?:reach|(?:commuting|driving)\s+distance)\s+of))")
_IN_IT = r"(?:in|within|around)(?:\s+(?:downtown|greater))?"
_OFTEN = r"(?:(?:currently|now|still|already|also|only|usually|often|gladly|happily|easily|certainly|absolutely|definitely|regularly)\s+)*"
_NOT = r"(?:(?:do\s+not|don['’]t|have\s+never|never)\s+)?"
_ABLE = (r"(?:(?:I\s+)?(?:can|could|would|will|may)|I['’](?:d|ll)|(?:(?:I\s+)?(?:am|would\s+be|will\s+be)|I['’](?:m|d\s+be|ll\s+be))\s+(?:\w+ly\s+)?"
         r"(?:happy|glad|able|willing|ready|free|available|prepared)\s+to|(?:I\s+)?(?:plan|hope|want|intend)\s+to|(?:happy|glad|able|willing|ready)\s+to)\s+"
         rf"{_OFTEN}(?:(?:like|love|prefer|be\s+(?:happy|glad|able|willing|ready))\s+to\s+)?{_OFTEN}")
_GO = r"(?:move|relocate|travel|commute|drive|fly|come|get)"
_GOING = r"(?:moving|relocating|travel+ing|commuting|driving|flying)"
_OPENS = r"(?:^[\s>*•-]*|\n\s*[-*•]\s+|[.!?;:,(]\s*)(?:(?:and|but|so|or|yes|since|because|as|though|although)\b,?\s+)?"
_THEN = rf"(?:{_OPENS}|\s(?:and|but|so|or)\s+)"
# What's right before a place, by what may follow: the town itself, or an office of the employer's, "the Duluth plant", which
# only what you could do, or how near it you live, may name.
_AT_A_PLACE = re.compile(
    rf"(?:{_THEN}(?:{_ABLE}(?:{_GO}\s+to|(?:be|live|stay|be\s+based|settle)\s+(?:{_IN_IT}|{_CLOSE})|visit|"
    rf"(?:work|travel|relocate|move|commute|be)\s+(?:from\s+)?anywhere\s+(?:in|within)|work\s+(?:on[ -]?site|in\s+person|full[ -]time\s+on[ -]?site)\s+in|"
    rf"work\s+(?:from\s+)?{_CLOSE})|"
    rf"(?:(?:(?:I\s+)?(?:am|would\s+be)|I['’](?:m|d\s+be))\s+)?(?:happy|glad|willing|ready)\s+to\s+work\s+{_IN_IT}|"
    rf"(?:I\s+)?{_OFTEN}{_NOT}{_OFTEN}(?:live|reside)\s+(?:{_IN_IT}|{_CLOSE})|I(?:['’]m|\s+am)\s+{_OFTEN}(?:(?:based|living|located)\s+)?(?:{_IN_IT}|{_CLOSE})|"
    rf"I(?:['’]m|\s+am)\s+{_OFTEN}(?:{_GOING}|open\s+to\s+(?:{_GOING}|relocation))\s+to|(?:I\s+)?{_OFTEN}(?:commute|travel|drive)\s+to|"
    rf"(?:I(?:\s+have|['’]ve)|have)\s+(?:family|friends|relatives|a\s+(?:home|house))\s+(?:{_IN_IT}|{_CLOSE})|"
    rf"I(?:\s+have|['’]ve)\s+(?:(?:always|never)\s+)?(?:lived|been\s+living)\s+(?:{_IN_IT}|{_CLOSE})|"
    rf"my\s+(?:family|partner|wife|husband|home|house)\s+(?:(?:is|lives?)\s+)?(?:{_IN_IT}|{_CLOSE})|the\s+(?:drive|commute)\s+to)|"
    rf"{_THEN}(?:I\s+)?(?:live|am|am\s+based)\s+in\s+(?-i:[A-Z])[\w'’.-]*(?:,?\s+(?-i:[A-Z])[\w'’.-]*){{0,3}},\s+{_CLOSE}|"
    rf"{_OPENS}I\s+(?:(?:used\s+to\s+live|lived|grew\s+up|was\s+(?:born|raised|born\s+and\s+raised))\s+(?:{_IN_IT}|{_CLOSE})|relocated\s+to))"
    rf"\s+(?:the\s+)?$", re.I)
_AT_AN_OFFICE = re.compile(rf"{_THEN}(?:{_ABLE}(?:{_GO}\s+to|(?:be|work)\s+(?:(?:on[ -]?site|in\s+person)\s+)?(?:in|at|from)|visit)|"
                           rf"(?:I\s+)?{_OFTEN}live\s+{_CLOSE}|I(?:['’]m|\s+am)\s+{_OFTEN}{_CLOSE})\s+(?:the|your)\s+$", re.I)
_AN_AREA = re.compile(r"\s+(?:metro\s+area|area|metro|region)\b", re.I)
_AN_OFFICE = re.compile(r"\s+(?:office|plant|site|campus|location|lab)\b", re.I)
# How such a clause goes on after its place: when, how often, for how long and for what, in these words and no others.
_WHEN_THERE = (
    r"(?:,?\s+(?!(?:my|a)\s+(?:job|role|position|start)\b)(?:as\s+(?:needed|required|well)|already|now|today|again|full|part|time|"
    r"myself|anyway|too|well|needed|required|if|by|within|next|"
    r"this|twice|once|every|each|any|most|short|notice|for|the|your|role|job|position|interview|since|until|years?|months?|weeks?|weekends?|"
    r"days?|times?|mornings?|a|an|few|couple|one|two|three|four|five|six|several|many|\d{1,4}|in|on|at|of|or|to|start|join|early|late|"
    r"january|february|march|april|may|june|july|august|september|october|november|december|mondays?|tuesdays?|wednesdays?|thursdays?|"
    r"fridays?|spring|summer|fall|autumn|winter|my|own|expense|wife|husband|partner|family|you|need|needs|want|me|it|that|when|whenever|"
    r"before|after|often|regularly|soon|right|away|be|near|takes|is|easy|short|fine|about|minutes?|hours?|with)(?=[\s.,;:!?)]|$))*")
_ENDS_THERE = re.compile(
    _WHEN_THERE + r"(?:\s*(?:$|[.;:!?)])|\n\s*[-*•]\s|,\s+(?=if\b|(?:about|just|only|not)\s+(?:an?\s+hour|\d))|"
    r",?\s+(?=(?:(?:and|but|so|or)\s+)?(?:I\s+)?(?:can|could|would|will|plan|want|hope|commute|"
    r"(?:am|have\s+been)\s+(?:happy|glad|willing|able|ready|open|free|available|there)|do\s+not\s+(?:need|mind)|don['’]t\s+(?:need|mind)|"
    r"have\s+(?:family|friends|a\s+car)|(?:(?!I\b)[\w-]+\s+){1,9}(?:works?|suits?)\s+(?:well\s+)?(?:for\s+)?me|"
    r"(?:my|the)\s+(?:family|partner|home|drive|commute))\b))", re.I)
# Or the place opens the clause, and it says only that you'd work or live there: "So Duluth is the site I'd work from" (#910).
_PLACE_FIRST = re.compile(rf"{_OPENS}$", re.I)
_ID_BE_THERE = re.compile(
    r"\s+is\s+(?:(?:the|a)\s+(?:site|office|plant|location|place|town|city)|where)\s+(?:that\s+)?I(?:['’](?:d|ll)|\s+(?:would|could|can|will))\s+"
    rf"{_OFTEN}(?:(?:like|love|prefer|want|choose|be\s+(?:happy|glad|able|willing|ready))\s+to\s+)?"
    r"(?:work\s+(?:from|at|in)|be\s+based(?:\s+(?:in|at|from))?|live(?:\s+in)?|move(?:\s+to)?|relocate(?:\s+to)?|commute\s+to)" + _ENDS_THERE.pattern, re.I)
# What a later line may say was done at the place just named: "I live in Duluth. I ran the plant there."
_DONE_THERE = re.compile(r"\b(?:there(?!\s+(?:is|are|was|were)\b)|local(?:ly)?|"
                         r"(?:in|at|for|of)\s+(?:the|this|that)\s+(?:same\s+)?(?:town|city|state|area|region))\b")
# Where the place opens its clause, a later "its plant" or "that plant" you ran is in doubt too: "I managed its plant" (#910).
_DONE_AT_IT = re.compile(r"\bI(?:['’]ve|\s+have)?\s+(?:\w+ly\s+)?(?:\w+ed|ran|run|led|built|oversaw|kept|held|set|wrote|taught)\b[^.\n]{0,80}?"
                         r"\b(?:its|here|(?:that|this)\s+(?:plant|site|office|lab|location|facility|place))\b", re.I)
_BE_THERE = re.compile(rf"\b(?:{_GO}|be|am|live|lived|stay)\s+there\b", re.I)


@functools.lru_cache(maxsize=256)
def _place_pattern(location: str) -> re.Pattern[str]:
    """The names of the job's own towns and states, from its location field, one or several in a row, and the country's."""
    pairs = [pair for place in location.split("\n")
             for pair in nearby.towns_beside(place) or [(town, "") for town in nearby.towns_alone(place)]][:PLACES_READ]

    def spelled(name: str) -> str:
        return r"\s+".join(map(re.escape, name.split()))
    names: dict[str, None] = {}
    for town, state in pairs:
        whole = spelled(score.US_STATES[state]) if state else ""
        names[spelled(town) + (rf"(?:,?\s+(?:{state}|{whole})(?![\w]))?" if state else "")] = None
        if whole:
            names[whole] = None
    country = rf"(?<![\w-])(?:{_COUNTRY})(?![\w-])"
    if not names:
        return re.compile(country)
    place = rf"(?i:{'|'.join(sorted(names, key=len, reverse=True))})(?![\w-])"
    return re.compile(rf"{country}|(?<![\w-]){place}(?:(?:,|,?\s+(?:and|or|to))\s+{place})*(?!\s+[A-Z])")


PLACE_CLAUSE = 200  # As much of a clause as is read on either side of its place.


def set_aside_places(text: str, location: str) -> str:
    """A text without the country's name and the job's own towns and states where the clause only says you live there or
    near it, are moving or travelling there, or can be (#871, #872). Any other clause that names one claims something of
    you, and keeps it. `location` is the job's places, a line each (store.places_listed), a board's text, so it vouches only
    for a town beside its state or alone. A paragraph is read as one, since a line may be cut anywhere."""
    pattern = _place_pattern(location)
    return "".join(_set_aside_in(paragraph, pattern) for paragraph in re.split(r"(\n[^\S\n]*\n)", text))


def _set_aside_in(text: str, places: re.Pattern[str]) -> str:
    going = {found.end() for found in _BE_THERE.finditer(text)}
    done = max((found.start() for found in _DONE_THERE.finditer(text) if found.end() not in going), default=-1)
    done_at_it = max((found.start() for found in _DONE_AT_IT.finditer(text)), default=-1)

    def blank(found: re.Match[str]) -> str:
        start, end = found.span()
        if done > end:
            return found.group(0)
        near = _AT_A_PLACE
        after = _AN_AREA.match(text, end)
        if not after and (after := _AN_OFFICE.match(text, end)):
            near = _AT_AN_OFFICE
        end_there = after.end() if after else end
        cut = max(0, start - PLACE_CLAUSE)
        # The "x" says a clause goes on past what's read of it, so it neither opens nor ends there.
        before = ("x" if cut else "") + text[cut:start]
        rest = text[end_there:end_there + PLACE_CLAUSE] + ("x" if len(text) > end_there + PLACE_CLAUSE else "")
        there = (near.search(before) and _ENDS_THERE.match(rest)
                 or not after and done_at_it < end and _ID_BE_THERE.match(rest) and _PLACE_FIRST.search(before))
        return re.sub(r"[^\n]", " ", found.group(0)) if there else found.group(0)
    return places.sub(blank, text)


# Where a paragraph ends for the tie check: at a blank row, or where a bullet starts.
TIE_PARAGRAPH = re.compile(r"\n[^\S\n]*\n|\n(?=\s*[-*•]\s)")


def confirmed_ties(text: str, lines: set[str], location: str, read: Callable[[str], str]) -> Counter[str]:
    """How often each sentence you confirmed stands in a letter or an answer, as `read` leaves it in the body tie_warnings
    judges. `text` is the draft as it prints and `lines` the confirmed lines for its kind of document, by their keys. A
    sentence is held to a line as every confirmed line is, by what prints, since the body reads "10" and "1⁰" as one and has
    lost the job's title and employer. One that says only "there" may mean any town, so it's never yours without its place."""
    places = _place_pattern(location)
    return Counter(" ".join(read(matchable(_BULLET.sub("", sentence, count=1))).split())
                   for paragraph in TIE_PARAGRAPH.split(text) if lines
                   for sentence in _sentences(" ".join(paragraph.split()))
                   if confirmations.key(sentence) in lines and places.search(matchable(sentence)))


def tie_warnings(body: str, sources: str, location: str, label: str, flagged: list[str],
                 yours: Counter[str] | None = None, today: date | None = None) -> list[str]:
    """A warning for each sentence of a letter or an answer that claims a tie to the job's town or state, such as family
    there, that no line of your sources gives (#948). A place in `flagged`, the terms already named as not on record, isn't
    named again. Read by the paragraph, as set_aside_places does. `yours` is the sentences you confirmed, from
    confirmed_ties: that many of each say no tie that needs a source. `today` is for how long a job you still have has run."""
    left = Counter(yours or {})
    places, states = _place_pattern(location), {name.lower(): code for code, name in score.US_STATES.items()}
    named = {word for term in flagged for word in term.lower().split()}
    year = (today or date.today()).year
    warnings: list[str] = []
    for paragraph in TIE_PARAGRAPH.split(body):
        earlier = ""
        for sentence in _sentences(" ".join(paragraph.split())):
            found = next((tie for tie in ties.found_in(sentence, places, earlier) if not re.fullmatch(_COUNTRY, tie.place)
                          and not named & set(re.findall(r"\w+", tie.place.lower())) and not ties.backed(tie, sources, places, states, year)), None)
            said = " ".join(_BULLET.sub("", sentence, count=1).split())
            if found and left[said] > 0:
                left[said] -= 1
            elif found:
                warnings.append(f"{label} claims a tie to {found.place} that no line of your sources gives, in "
                                f"{_BULLET.sub('', sentence, count=1)[:160]!r}. If it's true, add it to your fact bank; if not, take it out.")
            earlier = next((place[0] for place in places.finditer(sentence)), "")
    return list(dict.fromkeys(warnings))


# A job's requisition number, as a posting labels it: "Requisition ID: R-0145", "Req #: 5123", "Job ID JR2026528875".
# The number must have a digit in it and four characters or more, so "Job no. 1" names nothing.
REQUISITION_LABEL = (r"(?:requisition|req\.?|job|position|posting)(?:[ \t]+(?:id|number|no\.?|num))?[ \t]*[:#]?[ \t]*#?[ \t]*")
REQUISITION_ID = r"[A-Za-z]{0,6}[-_]?\d[\w-]{2,30}"
POSTED_REQUISITION = re.compile(
    rf"\b(?:requisition(?:[ \t]+(?:id|number|no\.?|num))?|req(?:\.|[ \t]*(?:id|#|no\.?|number))|job[ \t]*(?:id|#|no\.?|number)"
    rf"|(?:position|posting)[ \t]*(?:id|#|number))[ \t]*[:#]?[ \t]*#?[ \t]*({REQUISITION_ID})",
    re.I,
)
# Workday names a job by its path, which ends in the requisition: "/job/Remote/Lead-Engineer_REQ-14879-1", where -1
# numbers the posting of that requisition.
WORKDAY_POSTING = re.compile(r"-\d{1,2}$")


def requisitions(posting: str = "", source_key: str = "", source_id: str = "") -> list[str]:
    """The job's own requisition numbers, which a cover letter may cite: the board's id for the job, and any number the
    posting labels as its requisition or job id. A job added by hand has an id Pyrite made up, which no one cites."""
    found: list[str] = []
    source_id = str(source_id or "").strip()
    if source_id and not source_key.startswith("manual"):
        if source_id.startswith("/") and "_" in source_id:
            tail = source_id.rsplit("_", 1)[1]
            found += [tail, WORKDAY_POSTING.sub("", tail)]
        elif re.search(r"\d", source_id) and "/" not in source_id:
            found.append(source_id)
    found += [match.group(1).rstrip("-_") for match in POSTED_REQUISITION.finditer(posting or "")]
    # Longest first, so a posting's own suffix goes with it rather than leaving a stray number behind.
    return sorted({ident for ident in found if len(ident) >= 4 and re.search(r"\d", ident)}, key=lambda i: (-len(i), i))


def _set_aside_requisitions(body: str, idents: list[str]) -> str:
    """A letter's body with the job's requisition numbers blanked out: each as written anywhere, in any case, and its
    digits alone where a label says what they are, as in "requisition 0145" for R-0145.

    A short number on its own, such as 40000, reads as a measurement, and a posting can call any number its job id. So
    one of those is blanked only where a label says what it is, and "cut costs by $40000" is still checked."""
    for ident in idents:
        ident = matchable(ident).strip()
        digits = re.sub(r"\D", "", ident)
        if ident.isdigit() and len(ident) < SHORT_ID_DIGITS:
            body = re.sub(rf"\b{REQUISITION_LABEL}{re.escape(ident)}(?!\w)", " ", body, flags=re.I)
            continue
        body = re.sub(rf"(?<!\w){re.escape(ident)}(?!\w)", " ", body, flags=re.I)
        if digits != ident and len(digits) >= 4:
            body = re.sub(rf"\b{REQUISITION_LABEL}{re.escape(digits)}(?!\w)", " ", body, flags=re.I)
    return body


# The length of the meeting a letter asks for measures nothing: "Could we take 30 minutes to talk?", "I would welcome a
# 30-minute call", "I am glad to walk through it in a 30-minute call". It's read only in these shapes, each a request with
# a meeting in it, since the number is let by unchecked: "I cut a 30-minute call to 5" and "Could we take 30 minutes out of
# your nightly run?" are read as ever.
_LENGTH = (r"(?P<length>\d{1,2}(?:\s?(?:-|–|to|or)\s?|-\s(?:to|or)\s)\d{1,2}[\s-]?(?:minutes?|mins?)|"
           r"\d{1,2}[\s-]?(?:minutes?|mins?)|[12][\s-]?hours?)\b")
_ABOUT = r"(?:(?:about|around|just|only|even|maybe|perhaps|some|a|an|another|the)\s+){0,2}"
_MEETING = (r"\s+(?:(?:quick|short|brief|intro|introductory|first|initial|phone|video|zoom|teams|informal|virtual)\s+){0,2}"
            r"(?:call|chat|conversation|discussion|meeting|talk|screen|coffee)\b")
# What may follow a meeting that's asked for. "A 30-minute call to 5", "into" and "with every customer" say something else.
_MEETING_ENDS = (r"(?=\s*(?:[.?!,;:)]|$)|\s+(?:to\s+[a-z]|with\s+(?:you|your|the\s+(?:team|hiring))\b|(?:about|on|at|this|next|"
                 r"tomorrow|when|whenever|if|where|and|or|so|soon|sometime|early|later|in\s+the)\b))")
_YOU_OR_WE = r"\b(?:could|can|may|might|would|will|shall|should|do)\s+(?:we|you|I)\s+(?:please\s+|possibly\s+|perhaps\s+)?"
_WOULD_LIKE = (r"(?:\b(?:would|will)|['’]d|['’]ll)\s+(?:(?:gladly|really|very\s+much|also|be)\s+){0,2}"
               r"(?:welcome|appreciate|love|like|value|enjoy|grateful\s+for|glad\s+of)\s+")
# Within the thing to be talked through: no "I", so "the outage I resolved in a 45-minute call" is read as the claim it is.
_TOPIC = r"(?:(?!\bI\b|\bwe\b)(?:[^.?!;\n]|\.(?=\w))){0,240}?(?<!ed)(?<!\bwon)(?<!\bbuilt)(?<!\bfixed)"
_TALK = (r"(?:(?:walk|talk|take|run)\s+(?:you|your\s+team|the\s+team|(?:it|them|this|that)\s+through|through|about|over)|go\s+(?:through|over|into)|"
         r"show\s+you|tell\s+you|share|discuss|explain|describe|hear|compare)\b(?!\s+(?:how\s+I\s+)?(?:cut|saved))")
_WHEN = r"(?:this\s+(?:week|month)|next\s+(?:week|month)|sometime|soon|together|on\s+the\s+phone)"
_TO_TALK = (r"(?:to|for\s+(?:a|an))\s+(?:quick\s+|short\s+|brief\s+|phone\s+|video\s+)?"
            r"(?:talk|speak|chat|meet|discuss|connect|go\s+(?:through|over)|walk\s+through|hear|compare|call|conversation|discussion|meeting)\b")
MEETING_ASKED = tuple(re.compile(pattern, re.I) for pattern in (
    # "Could we take 30 minutes to talk?", "Do you have 20 minutes this week?".
    rf"{_YOU_OR_WE}(?:take|find|have|spare|set\s+aside|make|grab|get|schedule|book|share|borrow|use|offer)\s+{_ABOUT}{_LENGTH}"
    rf"(?=(?:\s+(?:of\s+your\s+time|with\s+you))?(?:\s+{_WHEN}){{0,2}}(?:\s*(?:[.?!]|$)|\s+{_TO_TALK}))",
    # "If you have 15 minutes, I would like to hear ...".
    rf"\bif\s+you\s+(?:have|had|can\s+spare|could\s+spare|can\s+find|could\s+find)\s+{_ABOUT}{_LENGTH}"
    rf"(?=(?:\s+(?:of\s+your\s+time|with\s+you))?(?:\s+{_WHEN}){{0,2}}(?:\s*(?:[.?!,]|$)|\s+{_TO_TALK}))",
    # "I would appreciate 30 minutes of your time."
    rf"{_WOULD_LIKE}{_ABOUT}{_LENGTH}(?=\s+(?:of\s+your\s+time|with\s+you|to\s+(?:talk|speak|chat|meet|discuss|connect))\b)",
    # "Can we talk for 30 minutes?", "I would welcome the chance to talk for 30 minutes."
    rf"(?:{_YOU_OR_WE}|{_WOULD_LIKE}(?:(?:the|a)\s+(?:chance|opportunity)\s+)?to\s+)(?:talk|speak|chat|meet|connect)\s+"
    rf"(?:with\s+you\s+)?for\s+{_ABOUT}{_LENGTH}",
    # "Could we set up a 30-minute call?", "Would you be open to a 30-minute call?", "I would welcome a 30-minute call."
    rf"(?:{_YOU_OR_WE}(?:set\s+up|schedule|have|find\s+time\s+for|arrange|book|do|hold|make\s+time\s+for|be\s+(?:open|free|up|available)"
    rf"\s+(?:to|for)|have\s+time\s+for)\s+|{_WOULD_LIKE}|\b(?:open|available|free)\s+(?:to|for)\s+)(?:a|an|another)\s+"
    rf"(?:quick\s+|short\s+|brief\s+)?{_LENGTH}{_MEETING}{_MEETING_ENDS}",
    # "Would a 30-minute call next week work for you?"
    rf"\b(?:would|might|could)\s+(?:a|an)\s+(?:quick\s+|short\s+|brief\s+)?{_LENGTH}{_MEETING}"
    rf"(?=(?:\s+{_WHEN}){{0,2}}\s+(?:work|suit|fit|be|help|make\s+sense)\b)",
    # "I am glad to walk through the pipeline and its measurements in a 30-minute call."
    rf"(?:\bI\s+(?:can|could)\s+|(?:\b(?:am|would\s+be|will\s+be|be)|['’]m|['’]d\s+be)\s+(?:glad|happy|pleased|delighted)\s+to\s+|"
    rf"{_WOULD_LIKE}to\s+){_TALK}{_TOPIC}\s(?:in|over|on|during)\s+(?:a|an)\s+(?:quick\s+|short\s+|brief\s+)?{_LENGTH}{_MEETING}{_MEETING_ENDS}",
))


def set_aside_meetings(body: str) -> str:
    """A letter's body with the length of each meeting it asks for blanked out, and nothing else of the line: every other
    number in it is checked as ever. Blanked to spaces, so each row and each word stays where it was."""
    for pattern in MEETING_ASKED:
        body = pattern.sub(lambda m: (m.group(0)[:m.start("length") - m.start()] + " " * len(m["length"])
                                      + m.group(0)[m.end("length") - m.start():]), body)
    return body


# A requisition number of only digits, and fewer than this many, could pass for a measurement.
SHORT_ID_DIGITS = 7
# The most words a company's name and a job's title can have and still be set aside as names. The board supplies
# both, so a "title" that packs in claims, such as "Principal Engineer, 15 years Rust, led a team of 400", isn't a
# name, and its numbers and terms need a source like any other text in the draft.
NAME_WORDS = {"company": 6, "title": 12}


def _as_name(phrase: str, words: int) -> str:
    """A company or title as it may be set aside: as it is, or nothing if it's too long, or holds more than one
    number, to be only a name."""
    return phrase if len(phrase.split()) <= words and len(re.findall(r"\d+", phrase)) <= 1 else ""


def _unfilled(line: str, title: str) -> str:
    """The first placeholder left in a line, or "". A bracket in the job's own title, as in "Staff Engineer [R228]", is the
    title's, unless the title is nothing but a placeholder itself."""
    found = PLACEHOLDER.search(line if PLACEHOLDER.fullmatch(title.strip()) else set_aside(line, title))
    return found.group(0) if found else ""


def disclaimer_patterns(guard: dict[str, Any]) -> list[str]:
    """The words under [guard] that open a denial, each written with a straight apostrophe also given with a curly one,
    since Word, Google Docs and a pasted letter write "haven’t" for "haven't" (#408)."""
    written = list(guard.get("disclaimers", []))
    return written + [curly for curly in dict.fromkeys(p.replace("'", "’") for p in written if "'" in p) if curly not in written]


def mentions(pattern: str | re.Pattern[str], text: str) -> list[claims.Mention]:
    """Each place a text says what a pattern under [guard] looks for, as `assay.claims.mentions` finds them, a percentage
    being the same however it's written, and so is a number: "4O%" with a letter for its zero is 40% (figures.in_digits).
    Every check that reads those patterns in a text finds them so, or one would let by what another blocks (#285)."""
    found = claims.mentions(pattern, text)
    read = figures.in_digits(text)
    if read != text:
        known = {mention.span() for mention in found}
        found += [claims.Mention(text, mention.span()) for mention in claims.mentions(pattern, read) if mention.span() not in known]
        found.sort(key=lambda mention: mention.span())
    return found


def _first_mention(pattern: str, text: str) -> re.Match[str] | None:
    """The first of mentions(). It answers as a match does, but has no groups."""
    return cast("re.Match[str] | None", next(iter(mentions(pattern, text)), None))


def _confidential_errors(text: str, blocked: list[tuple[str, str]], label: str) -> list[str]:
    """An error for each confidential term a text names, once for the same words however many patterns find them, as "margin of
    35%" and "margin of 35 percent" both do."""
    found: dict[tuple[int, int], str] = {}
    for pattern, where in blocked:
        if match := _first_mention(pattern, text):
            found.setdefault(match.span(), confidential(label, match, where))
    return list(found.values())


def _without_mentions(pattern: str, text: str, instead: str = " ") -> str:
    """A text with `instead` for each place it says what a pattern looks for."""
    pieces: list[str] = []
    last = 0
    for found in mentions(pattern, text):
        if found.end() <= max(last, found.start()):
            continue  # Nothing, or within the one before.
        if found.start() >= last:
            pieces += [text[last:found.start()], instead]
        last = found.end()
    return "".join([*pieces, text[last:]])


def explain(sentence: str, guard: dict[str, Any]) -> dict[str, Any]:
    """How the confidential and unsupported checks read one piece of text, for the Profile tab's test box. See
    `assay.claims.explain`: a sentence that passes there passes in a draft."""
    patterns = disclaimer_patterns(guard)
    seen = claims.explain(sentence, guard.get("forbidden", []), guard.get("unsupported", []), patterns)
    if (read := figures.in_digits(seen["text"])) != seen["text"]:  # As mentions() reads a draft.
        again = claims.explain(read, guard.get("forbidden", []), guard.get("unsupported", []), patterns)["hits"]
        seen["hits"] = sorted([*seen["hits"], *(hit for hit in again if hit not in seen["hits"])], key=lambda hit: (hit["start"], -hit["end"]))
    # A plain lack of your own denies in a draft (#463), and a denial that negates twice, or asks, makes its claim
    # there (#398), so each does here too.
    text = seen["text"]
    for hit in seen["hits"]:
        if hit["kind"] == "claim" and _lacked(claims.SENTENCE.split(text[:hit["start"]])[-1][-claims.DENIAL_WINDOW:],
                                              claims.SENTENCE.split(text[hit["end"]:])[0][:claims.DENIAL_WINDOW]):
            hit["kind"] = "denied"
        if hit["kind"] == "denied":
            whole = re.compile(r"\w*").match(text, hit["end"])
            if _affirmed(text, hit["start"], whole.end() if whole else hit["end"], patterns):
                hit["kind"] = "claim"
    seen["blocked"] = any(hit["kind"] != "denied" for hit in seen["hits"])
    return seen


# A draft cites the fact behind a number as [#id], an id the fact bank gives that fact as {#id} at the end of its line.
# The builder drops citations from the documents (tools/build_resume.py keeps the same pattern), and every check but
# the binding below reads the draft without them.
CITATION = re.compile(r"[ \t]*\[#([a-z0-9][a-z0-9-]{0,40})\]")
FACTS_FILE = "profile/facts.md"
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# A full stop that ends a word like these doesn't end the sentence: "the U.S. and Canada", "i.e. one per requirement".
ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]\.){1,3}|\b(?:vs|etc|approx|incl|req|no|nos|inc|co|corp|ltd|jr|sr|dr|mr|mrs|ms|st|dept"
                          r"|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|fig|est|cf|al)\.)$", re.I)
LEADING_CITATIONS = re.compile(r"(?:[ \t]*\[#[a-z0-9][a-z0-9-]{0,40}\])+[ \t]*")
# What a sentence may hold without citing a fact: dates and years measure nothing. A year is read by its place, not its
# value, below, since "Ran 2017 automated tests" is a count (#286).
UNCITED_KINDS = ("date", "day")
YEAR_NUMBER = re.compile(r"(?<![\d,.$€£])(?:19\d{2}|20\d{2}|2100)(?![\d%×]|[,.]\d)")
# The words a year follows: "in 2017", "since 2017", "Jun 2017", "fall 2019", "mid-2017", "graduated 2012".
YEAR_LEADS = {
    "in", "since", "from", "until", "till", "through", "thru", "by", "of", "during", "between", "before", "after",
    "circa", "c", "ca", "early", "mid", "late", "around", "year", "fy", "spring", "summer", "fall", "autumn", "winter",
    "q1", "q2", "q3", "q4", "h1", "h2", "class", "jan", "january", "feb", "february", "mar", "march", "apr", "april", "may",
    "jun", "june", "jul", "july", "aug", "august", "sep", "sept", "september", "oct", "october", "nov", "november", "dec",
    "december", "pre", "post", "graduated", "graduating", "founded", "established", "est", "joined",
}
# "Of" leads a year only after a word for part of a time: "the end of 2017", "most of 2019". "A fleet of 2017" is a count.
OF_TIME = {
    "end", "start", "beginning", "middle", "close", "rest", "remainder", "part", "most", "much", "all", "some", "half",
    "quarter", "year", "months", "spring", "summer", "fall", "autumn", "winter", "class", "jan", "january", "feb",
    "february", "mar", "march", "apr", "april", "may", "jun", "june", "jul", "july", "aug", "august", "sep", "sept",
    "september", "oct", "october", "nov", "november", "dec", "december",
}
# "The 2020 robot launch" names a year; "the 2017 tests" counts them, so "the" and its kind lead a year only when no
# plural follows before the phrase ends.
YEAR_DETERMINERS = {"the", "its", "our", "my", "their", "his", "her"}
# A change in an amount: "grew the fleet by 2017" or "(2017)" after one is how much, not when.
CHANGED = re.compile(r"\b(?:grew|grow|cut|reduc|increas|rais|improv|expand|shr[aiu]nk|drop|rose|rise|fell|boost|lower"
                     r"|decreas|doubl|tripl|shorten|sped|speed|trim|slash|added|adding)\w*", re.I)
# A year after one of those is still a count when a word it counts follows: "a fleet of 2017 robots". These may follow.
YEAR_FOLLOWERS = {
    "and", "or", "to", "through", "until", "till", "when", "while", "we", "i", "the", "a", "an", "as", "at", "on", "for",
    "with", "after", "before", "in", "into", "onward", "onwards", "then", "he", "she", "they", "it", "our", "my", "its",
    "where", "alone", "is", "was", "were", "had", "has", "have",
}
# What may join one year to the next in a list or range: "2017 – 2020", "2017, 2020 and 2023", "2017 to 2020".
YEAR_JOIN = re.compile(r"\s*(?:[–—‐‑-]|,|/|&|and|or|to|through|thru|until|till|,\s*and|,\s*or)\s*$", re.I)
YEAR_RANGE = re.compile(r"\s*(?:[–—‐‑-]|to|through|thru|until|till)\s*$", re.I)
YEAR_RANGE_AFTER = re.compile(r"\s*(?:[–—‐‑-]\s*|\s(?:to|through|thru|until|till)\s+)(?:present|now|current|today)\b"
                              r"|\s+(?:onwards?|forward)\b", re.I)
# A year standing alone as a part of a line: "B.S., Computer Engineering, 2012", "(2017)", "2017: joined the team".
YEAR_FIELD_BEFORE = re.compile(r"(?:^|[,(|·•]\s*|^\s*(?:[-+~=]\s+)?(?:\*\*)?)$")
YEAR_FIELD_AFTER = re.compile(r"^(?:\*\*)?\s*(?:$|[),|·•;:]|\.(?:\s|$))")
# Or ending a line after a degree or a school's name in capitals: "B.S. Computer Engineering 2012". Any other name
# could be a label for a count, as in "Robot Fleet 2017".
YEAR_AFTER_NAME = re.compile(r"\b[A-Z][\w.&'’]*\s+$")
# A field before a year that names an amount makes the number a count: "Fleet size, 2017", "Robots in fleet (2017)".
COUNT_LABELS = {"size", "count", "total", "number", "headcount", "volume", "quantity", "amount", "fleet", "units",
                "population", "budget", "revenue", "tally", "sum", "users", "customers", "robots", "tests", "runs"}
SCHOOLING = re.compile(r"(?:\b|^)(?:[BM]\.?[AS]\.?|B\.?Sc|M\.?Sc|B\.?Eng|M\.?Eng|Ph\.?D|MBA|Bachelor\w*|Master\w*|Doctor\w*"
                       r"|Degree|Diploma|Certificat\w*|University|College|Institute|School|Academy)(?:\b|$)")


def _counted(after: str) -> bool:
    """Whether a word that counts something follows a number: "2017 robots". A word that may follow a year doesn't."""
    follower = re.match(r"\s*([a-z][\w'’]*)", after)
    return follower is not None and follower.group(1) not in YEAR_FOLLOWERS


def _named_year(before: str, after: str) -> bool:
    """Whether "the" or its kind before a number opens a phrase it dates, as in "the 2020 robot launch": no plural in
    the words after it, so they aren't what it counts, as in "the 2017 automated tests"."""
    lead = re.search(r"([^\W\d_]+)\s+$", before)
    phrase = re.match(r"(?:\s+[a-z][\w'’-]*){1,4}", after)
    return lead is not None and lead.group(1).lower() in YEAR_DETERMINERS and phrase is not None \
        and not any(w.endswith("s") for w in phrase.group(0).split())


def _led(before: str) -> bool:
    """Whether the words before a number make it a year: "in 2017", "mid-2017", "the end of 2017", "Q3 2017"."""
    lead = re.search(r"(\b[QqHh][1-4]|[^\W\d_]+)[.-]?\s*$", before)
    if lead is None:
        return False
    word = lead.group(1).lower()
    if word not in YEAR_LEADS:
        return False
    if word == "of":
        noun = re.search(r"([^\W\d_]+)\s+of\s*$", before, re.I)
        return noun is not None and (noun.group(1).lower() in OF_TIME or noun.group(1).lower() == "as")
    return not (word == "by" and CHANGED.search(re.split(r"[;:,(]", before)[-1]))


def _named_field(before: str) -> bool:
    """Whether the field a year stands after, as in "Computer Engineering, 2012", is a name, such as a school's, an
    employer's or a degree, rather than a label for an amount, as in "Fleet size, 2017" or "Test count | 2017" (#367).
    Words in lowercase could be either, so the year isn't read as one: a draft says "in 2017" for that."""
    field = re.split(r"[,(|·•]", before.rstrip()[:-1])[-1] if before.strip() else ""
    field = re.sub(r"^\s*(?:[-+~=*]\s+)?", "", field).replace("*", "").strip()
    if not field:
        return True
    if SCHOOLING.search(field):
        return True
    words = field.split()
    return (_name_like(field) or (len(words) <= 8 and all(w[:1].isupper() or w[:1].isdigit() or w.lower() in NAME_JOINERS
                                                         for w in words))) \
        and _title_word(words[-1]) not in COUNT_LABELS and words[-1].lower() not in COUNT_LABELS


def _years(text: str) -> Iterator[re.Match[str]]:
    """The numbers from 1900 to 2100 in text that read as years by where they stand, not by their value alone: after
    "in", "since" or a month, in a range or list of years, or alone as a part of a line. "Ran 2017 tests" is a count,
    and so is a range or list a counted word follows, as in "ran 2017–2020 automated tests" (#336)."""
    found = list(YEAR_NUMBER.finditer(text))
    runs: list[list[re.Match[str]]] = []
    for match in found:
        if runs and YEAR_JOIN.fullmatch(text[runs[-1][-1].end():match.start()]):
            runs[-1].append(match)
        else:
            runs.append([match])
    for run in runs:
        first, last = run[0], run[-1]
        before, after = text[:first.start()], text[last.end():]
        ranged = len(run) > 1 and any(YEAR_RANGE.fullmatch(text[a.end():b.start()]) for a, b in zip(run, run[1:], strict=False))
        field = bool(YEAR_FIELD_BEFORE.search(before)) and bool(YEAR_FIELD_AFTER.match(after)) and _named_field(before)
        clause = re.split(r"[;:.!?]\s", before)[-1]
        if field and before.rstrip().endswith("(") and CHANGED.search(clause):
            field = False  # "Grew the fleet (2017)" says by how much.
        year = _led(before) or ranged or bool(YEAR_RANGE_AFTER.match(after)) or field \
            or (bool(YEAR_AFTER_NAME.search(before)) and bool(SCHOOLING.search(before)) and bool(YEAR_FIELD_AFTER.match(after)))
        # "The 2020 and 2023 robot launches" are years whatever follows, since two counts of one thing aren't listed so.
        listed = len(run) > 1 and not ranged and bool(re.search(r"\b(?:the|its|our|my|their)\s+$", before, re.I))
        if (year and not _counted(after)) or (len(run) == 1 and _named_year(before, after)) or listed:
            yield from run


def _without_dates(text: str) -> str:
    """Text with its dates and years blanked out, as a sentence needs no citation for them."""
    for kind in UNCITED_KINDS:
        text = NOT_MEASURED[kind].sub(lambda m: " " * len(m.group(0)), text)
    for found in reversed(list(_years(text))):
        text = text[:found.start()] + " " * len(found.group(0)) + text[found.end():]
    return text


def without_citations(text: str) -> str:
    return CITATION.sub("", text)


def printed(text: str) -> str:
    """Text as the documents print it: notes left out first, then citations, the order tools/build_resume.py and the
    fill sheet take them out in. Taken the other way round, a citation inside a note's markers, as in
    "<!-[#id]- Managed 400 engineers -->", would hide from the checks words that print (#280)."""
    return without_citations(COMMENT.sub("", text))


def unsupported_text(cfg: dict[str, Any], facts: str | None = None) -> str:
    """The lines your approved sources list under "Unsupported", and the fact bank given for a check's, if any. A
    denial may use the numbers they hold, as in "I have not worked under ISO 26262" (#284)."""
    texts = [_source_text(rel) for rel in dict.fromkeys(cfg["guard"]["approved_sources"])] + [facts or ""]
    return "\n".join(dict.fromkeys(line for text in texts for line in unsupported_claims(text)))


# A claim negated within a word, as in "No field failures went unreproduced", is affirmed by the negative before it.
# So is one compared with an amount: "never reproduced fewer than 212" claims 212 or more.
FUSED_NEGATIVE = re.compile(r"\b(?:un|non-?)[a-z]{3,}(?:ed|ible|able)\b|\b(?:fewer|less|more|greater)\s+than\b"
                            r"|\bat\s+(?:least|most)\b", re.I)


# A word that negates, besides the disclaimers in [guard]. Two in the clause that leads up to a denied claim, or in the
# claim's own words, cancel each other, so the sentence makes the claim: "Never once failed to reproduce X", "No X
# that wasn't reproduced", "Not under 60 X" (#354). A failure, a lack or an escape is one too, and so is a word
# negated within itself, "un-reproduced" or "irreproducible". "Failures" is a noun, so it isn't.
NEGATIVE = re.compile(
    r"\b(?:not|no|never|none|nobody|nothing|nowhere|neither|nor|without|cannot|absent|hardly|barely|rarely|seldom|beyond"
    r"|false|untrue|incorrect|wrong|den(?:y|ies|ied|ying))\b"
    r"|n['’]t\b|\bshort\s+(?:of|on)\b|\bfree\s+of\b|\b(?:under|below|beneath|fewer|less)\s+(?:than\s+)?\d"
    r"|\b(?:fail(?:s|ed|ing)?|lack(?:s|ed|ing)?|miss(?:es|ed|ing)?|escap(?:e|es|ed|ing)|avoid(?:s|ed|ing)?"
    r"|omit(?:s|ted|ting)?|neglect(?:s|ed|ing)?|refus(?:e|es|ed|ing)|declin(?:e|es|ed|ing)|stop(?:s|ped|ping)?"
    r"|ceas(?:e|es|ed|ing))\b"
    r"|\b(?:un|non)-?[a-z]{3,}(?:ed|ible|able)\b|\b(?:un|non)-[a-z]{3,}|\b(?:ir|im|il|in)[a-z]{3,}(?:ible|able)\b",
    re.I)
# A word for difficulty, doubt or inexperience before a claim, which a negative turns into praise: "Never had trouble
# reproducing X", "Not a beginner at X", "No gaps in X", "Not inexperienced in X" (#382), "Never doubted my X", "Never
# worried about X", "Never a hard time with X". So is a verb that a negative turns into praise: "I haven't forgotten my
# X", "I don't regret X", "I can't count how many X", "I can't wait to X", "I didn't expect to X so often", and a lie:
# "I'd be lying if I said I hadn't X" (#398). Only before it: in the claim's own words, as in a denied "gap analysis",
# it's what's claimed.
DOUBT = re.compile(
    r"\b(?:troubl(?:e|es|ed|ing)|struggl(?:e|es|ed|ing)|hesita(?:te|tes|ted|ting|tion|nt)|reluctan(?:t|tly|ce)|afraid"
    r"|fear(?:s|ed|ful)?|sh(?:y|ied|ies|ying)|difficult(?:y|ies)?|hurdles?|newcomers?|beginners?|novices?|rookies?"
    r"|strangers?|slouch|gaps?|shortages?|(?:in|un)experienced?|unfamiliar(?:ity)?|greenhorns?"
    r"|doubt(?:s|ed|ing|ful)?|worr(?:y|ies|ied|ying)|(?:hard|tough|rough)\s+(?:time|going)"
    r"|forg(?:et|ets|etting|ot|otten)|regret(?:s|ted|ting)?|count(?:s|ed|ing)?\s+(?:how|the\s+(?:times|number|ways))"
    r"|lying|liar|tir(?:e|es|ed|ing)\s+of|weary|bored|(?:get|gets|getting|got|gotten|grow|grows|grew|grown|become|became)"
    r"\s+tired)\b", re.I)
# A word for difficulty that a negative governs, a few words on, before a claim: "No problem reproducing X", "Never had
# an issue with X", "Not a challenge", "Not green in X" (#398). Only there: "I have not taken on the challenge of X"
# names a topic, and "I have not worked on green energy" no praise. And a wait or an expectation you deny having: "I
# can't wait to X", "I didn't expect to X so often", though not one denied of you: "I wasn't expected to hold X".
PRAISED = re.compile(r"(?:\b(?:no|not|never|without)|n['’]t)\s+(?:(?:had|have|has|having|found|find|faced|face|seen|met|"
                     r"run\s+into|ran\s+into|been|was|is|a|an|any|real|big|major|much|single|once|ever|really|so)\s+){0,3}"
                     r"(?:problems?|issues?|challenges?|worries|green)\b(?!-)"
                     r"|(?:\b(?:ca|could)n['’]t|\bcannot|\b(?:can|could)\s+(?:not|hardly))\s+wait\b"
                     r"|(?:\b(?:did|do|does|had|have|has)(?:n['’]t|\s+not)|(?<!\bwas\s)(?<!\bwere\s)\bnever)\s+"
                     r"(?:(?:really|ever|once|even)\s+)?expect(?:s|ed)?\b", re.I)
# The same after a claim, in its clause, once a negative leads up to it: "Never found X hard", "Never let my X lapse",
# "Never once let an X expire".
DOUBT_AFTER = re.compile(r"\b(?:hard(?![\s-]+real)|difficult|tough|challenging|daunting|laps(?:e|es|ed|ing)"
                         r"|expir(?:e|es|ed|ing)|a\s+(?:problem|challenge|struggle|stretch|hurdle|worry))\b", re.I)
# What a denied claim never did to you, after it in its clause, once a negative leads up to it: "No X audit has ever
# stumped me", "Not one X audit got past me" (#423).
BESTED_ME = re.compile(r"\b(?:stump(?:s|ed)?|beat(?:s|en)?|defeat(?:s|ed)?|trip(?:s|ped)\s+(?:me|us)\s+up|fool(?:s|ed)?"
                       r"|faze[ds]?|daunt(?:s|ed)?|intimidat(?:es|ed)|scare[ds]?|thr(?:ew|own|ows)|best(?:s|ed)|elud(?:es|ed)"
                       r"|overwhelm(?:s|ed)?|outsmart(?:s|ed)?|(?:get|gets|got|gotten|slip(?:s|ped)?|go(?:es)?|went|gone)"
                       r"\s+(?:past|by|beyond)|(?:get|gets|got|gotten)\s+the\s+better\s+of)\s+(?:me|us)\b", re.I)
# "My" after a negative of keeping, valuing or naming it, right before a denied claim: "I wouldn't trade my X", "I don't
# take my X lightly", "I'd be remiss not to mention my X", "Without my X, I couldn't have ...". Each says it's yours
# (#423). "I haven't finished my X" or "I haven't taken my X exam" doesn't, and isn't one.
KEPT_MINE = re.compile(r"\b(?:without|trad(?:e|es|ed|ing)|swap(?:s|ped|ping)?|exchang(?:e|es|ed|ing)|sell(?:s|ing)?|sold"
                       r"|give(?:s|n)?\s+up|gave\s+up|giving\s+up|part(?:ed|ing)?\s+with"
                       r"|mention(?:s|ed|ing)?|underestimat(?:e|es|ed|ing)|undervalu(?:e|es|ed|ing)|downplay(?:s|ed|ing)?"
                       r"|wast(?:e|es|ed|ing)|hid(?:e|es|ing|den)?|los(?:e|es|ing)|lost)\b"
                       r"(?:\s+[\w'’]+)?\s+(?:my|our)\s+(?:[\w-]+\s+)?$", re.I)
# Or after it, of taking it: "I don't take my X lightly", "I never took my X for granted".
TAKEN_LIGHTLY = re.compile(r"\b(?:lightly|for\s+granted)\b", re.I)
# A claim taken back after a negative, on others or on you, by a first person who has it: "Not everyone has X, but I
# do", "Many candidates don't have X. I do.", "I never had X before, but now I do" (#423), "I'm not X certified, but I
# am in practice", "..., but I effectively am" (#476). And "I don't" after others who lack it: "Others lack X; I don't."
# It reads on into the next sentence.
ECHOED = re.compile(r"[^.!?\n]{0,80}?(?:[,;:—–]\s*|[.!?]\s+|\s)(?:(?:but|and|yet|while|whereas|though|although)\s+)?"
                    r"(?:(?:now|today|already|still|certainly|definitely|actually)\s+)?(?P<who>I|we)\s+"
                    r"(?:(?:certainly|definitely|really|now|already|still|actually|effectively|essentially|practically"
                    r"|informally|unofficially)\s+)?"
                    r"(?:(?P<has>do|did|does|have|had|am|was)|(don['’]t|do\s+not|didn['’]t|did\s+not))"
                    r"(?:\s+(?:now|too|also|today|already|as\s+well|in\s+(?:practice|fact|effect|all\s+but\s+name)|informally"
                    # Or once: "I'm not X certified, but I was in 2019", "..., but I did before" (#476).
                    r"|unofficially|effectively|once|before|previously|back\s+then|at\s+one\s+point|until\s+recently"
                    r"|(?:in|until|till|through)\s+(?:19|20)\d\d"
                    # Or where: "..., but I was at Lakeshore Instruments", "..., but I did in my last role" (adv-takeback).
                    r"|(?:at|with)\s+(?-i:[A-Z])[\w&'’-]*(?:\s+(?-i:[A-Z])[\w&'’-]*){0,4}"
                    r"|in\s+(?:my|our|a|the)\s+(?:last|previous|prior|old|former|first|earlier)\s+(?:role|job|position|post"
                    r"|company|team|employer)"
                    # Or the first to have it, after a negative on others: "No other engineer held X; I was the first".
                    r"|(?P<first>the\s+(?:first|only)(?:\s+one)?)))?\s*(?:[.!;)]|,(?!\s*(?:however|though|but|on\s+the\s+other|in\s+fact))|$)",
                    re.I)
# The words a claim's pattern may stop short of, which say what it is: "certification" after "ISO 26262".
_CLAIM_HEAD = re.compile(r"(?:[\s-]+[A-Za-z][\w-]*){0,2}")


def _claim_phrase(text: str, start: int, end: int) -> str:
    """The claim at text[start:end] with the words after it that say what it is: "ISO 26262 certification"."""
    head = _CLAIM_HEAD.match(text, end)
    return text[start:end] + (head.group(0) if head else "")


# A negative that's a lack, which "I don't" takes back: "Others lack X; I don't."
LACKS = re.compile(r"\b(?:lack(?:s|ed|ing)?|miss(?:es|ed|ing)?|without)\b", re.I)
# "As", "like" or "than" right before such a first person, which compares: with a lack of your own, "I lack X, as I did
# at Lakeshore Instruments" says you lacked it then too, and still denies (#476); with a negative on others, "Not
# everyone has X as I do" and "No one has more X than I do" say you have it, and so, with a negative of your own, does
# "I don't have X as I did before" (adv-comparison).
COMPARED = re.compile(r"\b(?:as|like|than)\s+$", re.I)
# A clause whose subject is the first person, which a negative in it is said of: "I lack ", "We don't have ", "Still,
# I'm not ". Not "Not everyone has ", "No one I know has " or "Neither my team nor I held ".
OWN_SUBJECT = re.compile(r"\s*(?:(?:but|and|yet|so|though|although|still|sadly|frankly|honestly|admittedly|unfortunately"
                         r"|currently|today|now)\s*,?\s+)*(?:(?-i:I)|we)(?:['’]\w+)?\b", re.I)
# A denied claim taken back after it, by a first person who has it or has used it: in a clause about it, "I don't have
# X that I earned in 2019", "..., which I renewed last year", or in a clause that opens with "but", "though" or the like,
# a semicolon, a dash or the next sentence, or with an emphatic "do", and points back at it: "I lack X, but I do have it
# in practice", "...; I have used it daily", and after "but" with the "I" left out, "I lack X but have it in practice"
# (#476). What you'd like, plan or could do with it, as in "..., but I'd like to earn it", "... that I'd earn" or "...
# that I could point to", what others have, as in "teams that had it", and a clause about something else after a
# preposition, as in "... experience in roles that I held", aren't.
_KEPT_PAST = (r"(?:had|held|earned|got|gotten|gained|obtained|passed|completed|received|achieved|attained|secured|renewed"
              r"|kept|maintained|owned|possessed|used|applied|practi[sc]ed|implemented|worked\s+(?:to|with|under))")
_KEPT_NOW = (r"(?:have|has|hold|holds|earns?|gains?|obtains?|pass(?:es)?|completes?|receives?|achieves?|attains?"
             r"|secures?|renews?|keeps?|maintains?|owns?|possess(?:es)?|uses?|appl(?:y|ies)|practi[sc]es?|implements?"
             r"|works?\s+(?:to|with|under))")
_KEPT_ADVERBS = (r"(?:(?:also|since|already|first|once|recently|later|then|just|finally|still|now|proudly|actually"
                 r"|really|certainly|definitely|informally|unofficially|effectively)\s+)?")
# Past after "have", "had" or "'d", present after an emphatic "do", either alone.
_KEPT = (rf"(?:(?:(?:have|has|had)\s+|['’](?:ve|d)\s+){_KEPT_ADVERBS}{_KEPT_PAST}|(?:do|did|does)\s+{_KEPT_ADVERBS}"
         rf"{_KEPT_NOW}|{_KEPT_ADVERBS}(?:{_KEPT_PAST}|{_KEPT_NOW}))")
_KEPT_IT = (r"\s+(?:it|them|one(?!\s+(?:in|for|from|of|on|under|with|at)\s+(?!practice\b|fact\b)))\b"
            r"(?!\s+(?:on\s+(?:my|our|the)\s+(?:list|roadmap|radar|agenda|plan)|in\s+(?:mind|my\s+sights)|planned|scheduled"
            r"|booked|lined\s+up|covered|handled)\b)")
_TAKING_BACK = r"(?:(?:,\s*|\s+|\(\s*)(?:but|and|yet|while|whereas|though|although)\s+|[;:—–(]\s*|[.!?]\s+)"
# What leaves one of a denied claim out of the denial: "except", "apart from", "besides" (adv-takeback).
_EXCEPT = r"(?:,\s*|\s+|\(\s*)(?:except|apart\s+from|besides|other\s+than|aside\s+from|save|but)(?:\s+for)?\s+"
# Words for a credential, which "the" before points back to a denied one: "..., except the certificate I earned".
_CREDENTIAL = (r"(?:credentials?|certificates?|certifications?|certs?|exams?|examinations?|qualifications?|licen[cs]es?"
               r"|accreditations?|standards?)")
TAKEN_BACK = re.compile(
    # "... certification that I earned", "..., which I have held since 2019", "... that I hold".
    r"(?:\s+(?!(?:in|at|on|from|with|for|of|under|during|across|to|by|about|like)\b)[\w-]+){0,3}?\s*,?\s+(?:that|which)\s+"
    rf"(?:I|we)(?:\s+|(?=['’]))(?:{_KEPT}(?!\s+(?:to|no|not|never|been)\b)(?<!\bhave)(?<!\bhas)(?<!\bhad)"
    # Only where nothing follows, or when or where: "that I have read about" is about something else.
    rf"|(?:(?:(?:have|has|had)\s+|['’](?:ve|d)\s+){_KEPT_ADVERBS}had|{_KEPT_ADVERBS}(?:have|has|had))"
    r"(?=\s*(?:[.,;:!?)]|$)|\s+(?:since|for|until|till|from|in|at|now|today|already|still|again|ever|before"
    r"|previously)\b))"
    # "..., but I do have it in practice", "...; I have used it daily", ". I do hold it informally".
    rf"|[^.!?\n]{{0,80}}?{_TAKING_BACK}(?:(?:now|today|already|still|actually|in\s+practice|in\s+fact|effectively|really)"
    rf"\s*,?\s+)?(?:I|we)(?:\s+|(?=['’])){_KEPT}{_KEPT_IT}"
    rf"|[^.!?\n]{{0,80}}?\b(?:I|we)\s+(?:do|did|does)\s+{_KEPT_ADVERBS}{_KEPT_NOW}{_KEPT_IT}"
    # "..., except the one I earned in 2019", "..., apart from the one I hold" (adv-takeback).
    rf"|[^.!?\n]{{0,80}}?{_EXCEPT}(?:the|my|our|that|this)\s+(?:(?:same|very|only|actual)\s+)?(?:ones?|{_CREDENTIAL})\s+"
    rf"(?:(?:that|which)\s+)?(?:I|we)(?:\s+|(?=['’])){_KEPT}(?!\s+(?:to|no|not|never)\b)",
    re.I)
# The same without "it", in words of its own: a word for a credential after "the", as in "..., but I passed the exam"
# or "..., but I hold the credential", or alone, as in "..., but I earned certification in 2019"; a word for having
# one, as in "..., but I got certified in 2019", "..., but I qualified in 2019" or "...; in practice I am certified";
# or a word that shares its stem with the claim's, as "certified" does with "certification" (adv-takeback). Only where
# nothing follows but when or where, or a word that points back at it, as in "..., but I am certified in it", so
# "..., but I am qualified for the role", "..., but I passed the CAN exam" and "..., but I'm a certified scrum master"
# say something else, and what you'd like or are working toward, as in "..., but I hope to get certified", never takes
# it back. And knowing it or being skilled in it: "..., but I know it well", "..., but I'm trained in it".
_CREDENTIALED = r"(?:certified|qualified|accredited|licensed|licenced|chartered)"
_WHEN_OR_WHERE = (r"(?=\s*(?:[.,;:!?)]|$)|\s+(?:since|until|till|from|at|now|today|already|still|again|before|previously|once"
                  r"|too|also|as\s+well|myself|informally|unofficially|effectively|anyway|though|early|recently|later|first"
                  r"|then|years?\s+ago|last\s+(?:year|month|week|spring|summer|autumn|fall|winter)|back\s+(?:then|in)"
                  r"|in\s+(?:(?:19|20)\d\d|practice|fact|effect|all\s+but\s+name|the\s+end|my\s+(?:last|previous|old)\s+(?:role|job))"
                  r"|for\s+(?:\d+|a\s+(?:while|year|decade)|years|months|over|several|many|two|three|four|five|six|seven|eight"
                  r"|nine|ten)|on\s+the\s+(?:job|side)|through\s+work|with\s+distinction"
                  r"|(?:in|to|under|against)\s+(?:it|them|that|this|the\s+(?:same\s+)?(?:standard|norm|scheme|one|level)))\b)")
_VERSED = (r"(?:(?:well|deeply|highly|very|thoroughly|fully)[\s-]+)?(?:trained|versed|experienced|skilled|proficient|fluent"
           r"|expert|practi[sc]ed|seasoned|familiar|competent|knowledgeable|grounded|steeped)\s+(?:in|with|on|under)\s+(?:it|them)\b")
_KNOWN = (r"(?:know|knew|understand|understood)\s+(?:it|them)\s+(?:well|thoroughly|deeply|inside\s+out|in\s+depth|intimately)\b"
          r"|(?:mastered|learned|learnt)\s+(?:it|them)(?=\s*(?:[.,;:!?)]|$)|\s+(?:on|at|in|through|from|during|while|when|years?"
          r"|early|already|long)\b)")
_BEEN = rf"(?:['’]m|am|are|was|were|(?:['’]ve|have|has|had)\s+{_KEPT_ADVERBS}been)"
_BECAME = (rf"(?:{_BEEN}|(?:['’]ve|have|has|had)\s+{_KEPT_ADVERBS}(?:become|got|gotten)|became|become|got|gotten|get"
           r"|went\s+on\s+to\s+(?:get|become))")
TAKEN_BACK_WORDED = re.compile(
    rf"(?:{_TAKING_BACK}|{_EXCEPT}(?:that\s+)?)(?:(?:now|today|already|still|actually|in\s+practice|in\s+fact|effectively"
    rf"|really|since\s+then|later|eventually)\s*,?\s+)?(?:I|we)(?:\s+|(?=['’])){_KEPT_ADVERBS}"
    rf"(?:{_BEEN}\s+{_KEPT_ADVERBS}(?P<versed>{_VERSED})"
    rf"|(?:(?:have|had|['’]ve)\s+)?(?P<known>{_KNOWN})"
    rf"|(?:{_BECAME}\s+{_KEPT_ADVERBS}(?:(?:fully|officially|formally)\s+)?(?P<state>[a-z]+(?:ed|en))"
    rf"|{_KEPT}\s+(?P<thing>(?:the|my|our|that|this)\s+(?:(?:same|very|actual|full)\s+)?{_CREDENTIAL}"
    rf"|certification|accreditation|qualification|licensure)"
    rf"|(?P<done>{_CREDENTIALED})){_WHEN_OR_WHERE})",
    re.I)
# How far into what follows a claim a take-back may begin: within its sentence, or where the next one does.
_TAKE_BACK_REACH = re.compile(r"[^.!?\n]{0,80}")


def _taken_back_worded(line_after: str, claim: str) -> bool:
    """Whether what follows a denied claim takes it back in words of its own, as TAKEN_BACK_WORDED reads them: a
    credential, a word for having one, knowing it or being skilled in it, or a word that shares six letters or more of
    its start with a word of the claim's, as "certified" does with "certification" (adv-takeback)."""
    reach = _TAKE_BACK_REACH.match(line_after)
    for found in TAKEN_BACK_WORDED.finditer(line_after):
        if reach is None or found.start() > reach.end():
            break
        state = (found.group("state") or "").lower()
        if (found.group("thing") or found.group("done") or found.group("versed") or found.group("known")
                or re.fullmatch(_CREDENTIALED, state)
                or len(state) >= 6 and any(word[:6] == state[:6] for word in re.findall(r"[a-z]{6,}", claim.lower()))):
            return True
    return False


# The same after "but" or the like with the "I" left out, which only a denial of your own takes back: "I lack X but
# have it in practice". In "Most teams don't have X but use it" the teams do.
KEPT_TOO = re.compile(rf"[^.!?\n]{{0,80}}?(?:,\s*|\s+)(?:but|and|yet|though|although)\s+{_KEPT}{_KEPT_IT}", re.I)
FIRST_PERSON_CLAUSE = re.compile(r"\b(?-i:I)\b|\bwe\b|\bI['’]", re.I)
# A word for difficulty right after a claim that a negative leads up to, with nothing between them but words such as
# "had" or "any", which says it was never a problem, so it was done: "I have had no X issues", "I never had X problems"
# (#476). "I have not solved X problems" denies solving them.
NEGATIVE_RIGHT_BEFORE = re.compile(r"(?:\b(?:no|not|never|without)|n['’]t)\s+(?:(?:had|have|has|having|found|faced|seen"
                                   r"|met|run\s+into|ran\s+into|been|a|an|any|real|big|major|much|single|serious|once|ever"
                                   r"|really|so)\s+){0,3}$", re.I)
TROUBLE_AFTER = re.compile(r"\s*(?:[\w-]+\s+)?(?:problems?|issues?|challenges?|troubles?|difficult(?:y|ies)|worries"
                           r"|struggles?|hiccups?|headaches?|setbacks?|failures?|findings?|non-?conformit(?:y|ies)"
                           r"|incidents?|defects?|errors?|bugs?|mistakes?|violations?"
                           # And words for a shortcoming: "I have no X gaps", "... no X blind spots" (adv-takeback).
                           r"|gaps?|weakness(?:es)?|weak\s+spots?|blind\s+spots?|doubts?|recalls?|shortcomings?"
                           r"|deficienc(?:y|ies)|holes)\b(?!-)", re.I)
# Where the clause after a denied claim ends: a question, as "Who hasn't X?" or "Isn't X what I did every week?", asks
# the reader to agree (#398).
QUESTION_END = re.compile(r"[.!?](?=\s|$)")
# Where the sentence of a denial starts: after a full stop, a question or exclamation mark, or a line break, so the
# negative of the line above, "I haven't led audits", is never read as this one's second.
DENIAL_SENTENCE = re.compile(r"[.!?]\s|\n")
# Where a clause starts, as the assay reads one, but not at a new subject: "Never have I not reproduced X" negates
# twice whoever's speaking.
DENIAL_CLAUSE = re.compile(r"[;,:()]|\s[-–]\s|—|\b(?:but|however|although|though|whereas|while|and|after|before|when|which|"
                           r"who|where|since|because|then)\b", re.I)
# And after the claim, at "so" or "as" too, before a subject and its verb, which start a clause there unless a word for
# difficulty follows: "I have never worked under X so it would be a stretch" gives a reason, while "never found X so
# hard" praises and "an X audit as a lead that I couldn't pass" goes on with the claim (#423).
AFTER_CLAUSE = re.compile(rf"{DENIAL_CLAUSE.pattern}|\b(?:so|as)\b(?!\s+(?:hard|difficult|tough|challenging|daunting|much"
                          r"|many|far|very|well|long|often|easy|easily)\b)(?=(?:\s+[\w'’]+){1,2}?\s+(?:would|will|was|were|is"
                          r"|are|could|might|may|had|has|have|did|do|does|seemed|seems|felt|became|made|got|kept|can|cannot)\b)",
                          re.I)


# A negative after a denied claim, in a clause about it with a subject of its own: "...an X audit I couldn't pass",
# "...no X audit we haven't passed", and a lack there: "I lack X like I lack a pulse" (#463).
NEGATED_AFTER = re.compile(r"\b(?:I|we|that)\b(?:\s+[\w'’]+)?(?:\s+(?:not|never|lack(?:s|ed)?|(?:am|are|was|were)\s+missing)\b"
                           r"|n['’]t\b|['’](?:m|re)\s+missing\b)", re.I)
# A plain lack of your own right before a claim, which denies it as "I have not" does, though for the assay only a
# negative under [guard] opens a denial and "lack" isn't one: "I lack X", "I still lack X", "I am missing X", "I lack
# experience with X", "Neither I nor my team held X". It opens its clause, so "Teams that lack X hire me", "Few would
# say I lack X" and "Who says I lack X?" claim X as before (#463).
HELD_VERB = (r"(?:(?:has|have|had)\s+)?(?:(?:ever|yet)\s+)?(?:held|had|has|have|hold|holds|earned|obtained|gained|got"
             r"|gotten|achieved)")
LACK_BEFORE = re.compile(
    r"(?:^\s*(?:[-+*•]\s+)?|[,;:(]\s*|\s[-–]\s+|—\s*|\b(?:and|but|yet|though|although|while|whereas|so)\s+)"
    r"(?:(?:I|we)\s+(?:(?:still|currently|also|presently|unfortunately|simply)\s+)?(?:lack|am\s+(?:still\s+)?missing"
    r"|are\s+(?:still\s+)?missing)|(?:I['’]m|we['’]re)\s+(?:still\s+)?missing"
    rf"|neither\s+(?:I|we)\s+nor\s+(?:my|our|any)\s+(?:[\w-]+\s+){{0,2}}?{HELD_VERB}"
    rf"|neither\s+(?:my|our)\s+(?:[\w-]+\s+){{0,2}}?nor\s+(?:I|we)\s+{HELD_VERB})"
    r"\s+(?:(?:any|a|an|the|formal|hands-on|direct|practical|professional|prior|real)\s+)?"
    r"(?:(?:experience|expertise|exposure|knowledge|background|familiarity|grounding|training)\s+"
    r"(?:with|in|of|on|under|using)\s+)?$", re.I)
# Or a claim the words right after it say you don't have, ending the sentence: "X is something I don't have", "X is
# something I still lack". "X is something I don't lack" and "... I don't have to prove" claim it (#463).
LACK_AFTER = re.compile(
    r"(?:\s+[\w-]+){0,3}?\s+(?:is|remains)\s+(?:(?:still|currently)\s+)?(?:something|one\s+thing"
    r"|a\s+(?:credential|certification|qualification|skill|thing))\s+(?:that\s+)?(?:I|we)\s+(?:(?:still|currently)\s+)?"
    r"(?:(?:don['’]t|do\s+not|haven['’]t|have\s+not)\s+(?:yet\s+)?(?:have|hold|got|gotten|earned)|lack|am\s+missing)"
    r"(?:\s+yet)?\s*[.!]?\s*$", re.I)
# What may stand before such a claim in its sentence: nothing, or a word such as "the" or "formal".
LACK_SUBJECT = re.compile(r"(?:^\s*(?:[-+*•]\s+)?|[;:]\s*)(?:(?:the|a|an|any|formal)\s+)?$", re.I)
# What an unsupported claim's message adds when a negative in its sentence doesn't deny it, as in "Teams that lack X
# hire me" or "Few would say I lack X", so the writer knows how to (#463).
TRIED_DENIAL = re.compile(r"\b(?:not|no|never|none|nobody|nothing|neither|nor|without|lack(?:s|ed|ing)?|miss(?:es|ed|ing)?)\b"
                          r"|n['’]t\b", re.I)
PLAINLY = (". Its negative doesn't deny it: to say you don't have it, say so plainly right before it, as in \"I don't "
           "have ...\" or \"I have not worked under ...\", or leave it out.")


def _negatives(text: str, disclaimers: list[str], before: int = 0) -> int:
    """How many negatives text holds, each counted once however many patterns find it, with the words for doubt in its
    first `before` characters, the clause that leads up to a claim. "Neither ... nor" is one (#463)."""
    spans: list[tuple[int, int]] = [m.span() for m in NEGATIVE.finditer(text)] + [m.span() for m in DOUBT.finditer(text, 0, before)]
    for pattern in disclaimers:
        try:
            spans += [m.span() for m in re.finditer(pattern, text, re.I) if m.end() > m.start()]
        except re.error:
            continue
    neither = re.search(r"\bneither\b", text, re.I)
    if neither:
        spans = [(start, end) for start, end in spans if start < neither.end() or text[start:end].lower() != "nor"]
    count, reach = 0, -1
    for start, end in sorted(spans):
        if start >= reach:
            count += 1
        reach = max(reach, end)
    return count


def _affirmed(text: str, start: int, end: int, disclaimers: list[str]) -> str | None:
    """Why a denied claim at text[start:end] is made after all, or None when it's denied: "fused" for a negative before
    a negated word or a comparison, "twice" for two negatives, "question" for a question with a negative in it, "mine"
    for "my" after a negative of keeping it, and "echo" for a negative taken back, as in "..., but I do" (#423).
    The claim's words are read whole, since a pattern may end inside one, with the clause that leads up to them: a
    negative in a clause before it, as in "Without a budget, I have not ...", is about something else, and a question
    in a clause after it, as in "I have not done X, is that a problem?", asks about something else."""
    claim = text[start:end]
    if FUSED_NEGATIVE.search(claim):
        return "fused"
    # The assay reads no further back than this for the negative that denies a claim.
    before = text[max(0, start - claims.DENIAL_WINDOW):start]
    opening = list(DENIAL_SENTENCE.finditer(before))
    clause = DENIAL_CLAUSE.split(before[opening[-1].end() if opening else 0:])[-1]
    if _negatives(clause + claim, disclaimers, len(clause)) >= 2 or PRAISED.search(clause):
        return "twice"
    if KEPT_MINE.search(clause[-80:]):
        return "mine"
    # Or one after it, of what you did to it: "I haven't met an X audit I couldn't pass" says you passed them all. Or a
    # word for difficulty or a lapse: "Never found X hard", "Never let my X lapse", or what it never did to you: "No X
    # audit has ever stumped me". Read only to "so" or "as", which give a reason: "... so it would be a stretch".
    window = text[end:end + claims.DENIAL_WINDOW]
    line_after = window.split("\n", 1)[0]
    after = AFTER_CLAUSE.split(line_after)[0]
    rest = DENIAL_SENTENCE.split(after)[0]
    negated = _negatives(clause, disclaimers)
    if negated and (NEGATED_AFTER.search(rest) or DOUBT_AFTER.search(rest) or BESTED_ME.search(rest)
                    or (NEGATIVE_RIGHT_BEFORE.search(clause) and TROUBLE_AFTER.match(line_after))):
        return "twice"
    if negated and re.search(r"\b(?:my|our)\s+(?:[\w-]+\s+)?$", clause[-40:]) and TAKEN_LIGHTLY.search(rest):
        return "mine"
    # "I lack X, not Y" or "..., but not Y": the "not" undoes the lack or negative before it, so Y is claimed, unless
    # "either" says both are denied (adv-takeback). "Not even Y" or "not one Y" goes on denying.
    sentence = before[opening[-1].end() if opening else 0:]
    clauses = DENIAL_CLAUSE.split(sentence)
    if (len(clauses) > 1 and re.search(r"(?:,|\bbut)\s*not\s+(?:(?:the|a|an|my|our)\s+)?$", sentence, re.I)
            and re.fullmatch(r"\s*not\s+(?:(?:the|a|an|my|our)\s+)?", clause, re.I)
            and (LACKS.search(clauses[-2]) or _negatives(clauses[-2], disclaimers))
            and not re.search(r"\b(?:either|neither|nor)\b", rest, re.I)):
        return "twice"
    echo = ECHOED.match(line_after) if negated else None
    if echo and OWN_SUBJECT.match(clause) and (
            (COMPARED.search(line_after, 0, echo.start("who")) and LACKS.search(clause)) or echo.group("first")):
        # "I lack X, as I did at Lakeshore Instruments" compares your own past lack, and "I lack X; I was the only one"
        # says who else lacked it: both still deny.
        echo = None
    if (echo and (echo.group("has") or LACKS.search(clause))) or (negated and (
            TAKEN_BACK.match(line_after) or (FIRST_PERSON_CLAUSE.search(clause) and KEPT_TOO.match(line_after))
            or _taken_back_worded(line_after, _claim_phrase(text, start, end)))):
        return "echo"
    closing = QUESTION_END.search(DENIAL_CLAUSE.split(line_after)[0])
    return "question" if closing and closing.group(0) == "?" else None


def _lacked(before: str, after: str) -> bool:
    """Whether a sentence denies the claim between `before` and `after` with a plain lack of your own (#463)."""
    return bool(LACK_BEFORE.search(before) or LACK_SUBJECT.search(before) and LACK_AFTER.match(after))


def _disclaimed(before: str, after: str, disclaimers: list[str]) -> bool:
    """Whether a sentence denies the claim between `before` and `after`: as the assay reads a denial, or with a plain
    lack of your own (#463)."""
    return claims.disclaimed(before, after, disclaimers) or _lacked(before, after)


def _unsupported(text: str, patterns: list[str], disclaimers: list[str], label: str) -> tuple[list[str], list[str]]:
    """The errors for unsupported claims, and the words of each claim denied, as claims.unsupported gives them, with a
    plain lack of your own read as a denial too. A sentence whose negative doesn't deny its claim is told how to (#463)."""
    errors, denied = [], []
    for sentence in claims.SENTENCE.split(text):
        claimed = False
        for match in (m for pattern in patterns for m in mentions(pattern, sentence)):
            if _disclaimed(*claims.either_side(sentence, match), disclaimers):
                denied.append(match.group(0))
            else:
                claimed = True
        if claimed:
            errors.append(f"{label} makes an unsupported claim: {sentence.strip()[:140]!r}"
                          + (PLAINLY if TRIED_DENIAL.search(sentence) else ""))
    return errors, denied


def denials(text: str, disclaimed: list[str], label: str, disclaimers: list[str] | None = None,
            reported: list[str] | None = None) -> tuple[list[str], list[str]]:
    """The denials that deny, and an error for each that negates twice and so makes its claim: "No field failures went
    unreproduced" says every one was (#326), and so does "No field failures I could not reproduce" (#354), "I haven't
    forgotten my X" and "Who hasn't X?" (#398). See _affirmed. A sentence `reported` already, as claims.unsupported
    reports one making a claim, isn't reported again (#423)."""
    errors, refused = [], set()
    for span in dict.fromkeys(disclaimed):
        why = None
        line = ""
        for found in re.finditer(re.escape(span) + r"\w*", text):
            # Only where the sentence denies it: the same words claimed in another sentence are reported as a claim
            # already, and a denial that reads twice there isn't this one (#423).
            before = text[max(0, found.start() - claims.DENIAL_WINDOW):found.start()]
            before = claims.SENTENCE.split(before)[-1]
            after = claims.SENTENCE.split(text[found.start() + len(span):found.start() + len(span) + claims.DENIAL_WINDOW])[0]
            if not _disclaimed(before, after, disclaimers or []):
                continue
            sentence = f"{before}{span}{after}".strip()[:140]
            if reported and any(error.startswith(f"{label} makes an unsupported claim: {sentence!r}") for error in reported):
                continue
            line = text[text.rfind("\n", 0, found.start()) + 1:].split("\n", 1)[0].strip()
            why = _affirmed(text, found.start(), found.end(), disclaimers or [])
            if why:
                break
        if why == "fused":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. A negative before a negated word, or before a "
                       "comparison such as \"fewer than\", affirms it.")
        elif why == "twice":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. It's denied with two negatives, as in \"never "
                       "failed to\", \"none that weren't\", \"never had trouble\", \"had no ... issues\" or \"haven't forgotten\", and "
                       "two negatives affirm it. Deny it with one plain negative, as in \"I have not ...\", or leave it out.")
        elif why == "mine":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. \"My\" after a negative, as in \"I wouldn't "
                       "trade my ...\", \"I don't take my ... lightly\" or \"without my ...\", says it's yours. Deny it with "
                       "one plain negative, as in \"I have not ...\", or leave it out.")
        elif why == "echo":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. A negative taken back, as in \"Not everyone "
                       "has ..., but I do\", \"Others lack ...; I don't\", \"I lack ..., but I do have it\" or \"I don't have ... "
                       "that I earned\", says you have it. Deny it with one plain negative, as in \"I have not ...\", or "
                       "leave it out.")
        elif why == "question":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. A question with a negative in it, as in \"Who "
                       "hasn't ...?\", asks the reader to agree, so it affirms it. Deny it with one plain negative, as in "
                       "\"I have not ...\", or leave it out.")
        else:
            continue
        refused.add(span)
        if message not in errors:
            errors.append(message)
    return errors, [span for span in disclaimed if span not in refused]


def denied_line(span: str, patterns: list[str], lines: list[str]) -> str:
    """The lines under "Unsupported" that a denial denies: each that a pattern matching the denial matches too. A
    pattern about a percentage needs one, so each line is also tried with one on either side, as unenforced_claims
    does. A line about something else isn't what the denial is about, so its numbers aren't the denial's to use."""
    matching = []
    for pattern in patterns:
        try:
            compiled = re.compile(pattern, re.I)
        except re.error:
            continue
        if mentions(compiled, span):
            matching.append(compiled)
    return "\n".join(line for line in lines if any(mentions(p, text) for p in matching for text in (line, f"50% {line} 50%")))


def denial_errors(label: str, denied: list[tuple[str, str]], patterns: list[str], unsupported: str, also: str = "") -> list[str]:
    """Each number a denial uses that the line it denies doesn't hold. A denial cites nothing for the claim it denies,
    so its numbers can only be that claim's: one borrowed from another fact, cited or not, or from another line under
    "Unsupported", would let a misread denial hide its claim (#284, #326). `denied` holds each denial as written and as
    its numbers are read. `also` is text a denial may use too, such as a brief's posting."""
    errors: list[str] = []
    lines = unsupported.splitlines()
    for span, read in denied:
        held = f"{denied_line(span, patterns, lines)}\n{also}"
        for error in number_errors(label, read, held, f"in its denial of {span.strip()[:80]!r} that the line it denies "
                                   "under \"Unsupported\" doesn't hold"):
            if error not in errors:
                errors.append(error + ". A denial may use only the numbers of what it denies.")
    return errors


def fact_bank(cfg: dict[str, Any]) -> str:
    """The fact bank's own text, ids and all, when it's an approved source."""
    return confirmations.without(_source_text(FACTS_FILE)) if FACTS_FILE in cfg["guard"]["approved_sources"] else ""


def _sentences(line: str) -> list[str]:
    """A line's sentences, each with the citations written after it, as in "Ran 212 tests. [#hil-bench]"."""
    pieces: list[str] = []
    start = 0
    for match in SENTENCE_END.finditer(line):
        # Only the word before the stop can be an abbreviation, so only the last few characters are read, whatever the
        # length of the sentence so far (#385).
        if not ABBREVIATION.search(line, max(start, match.start() - 12), match.start()):
            pieces.append(line[start:match.start()])
            start = match.end()
    pieces.append(line[start:])
    parts: list[str] = []
    for part in pieces:
        # Citations that open a part came after the full stop before them, so they belong to the sentence before.
        leading = LEADING_CITATIONS.match(part)
        if parts and leading and leading.end():
            parts[-1] += " " + leading.group(0).strip()
            part = part[leading.end():]
        if part.strip():
            parts.append(part)
    return parts


def contact_error(label: str, drafted: str | None, approved: str) -> str:
    """A draft whose contact line isn't the approved one: what it reads, and how to fix one from before a change in Name
    and contact, which no rebuild changes (#429)."""
    said = f"{label} contact line doesn't match the approved one."
    if not drafted:
        return said
    return (f"{said} It reads {drafted[:160]!r}: if that's your contact line from before you changed it, change it to "
            f"{approved[:160]!r}{ELSEWHERE}.")


def binding_errors(text: str, label: str, facts: str, contact_line: str | None, set_aside_text: Callable[[str], str]) -> list[str]:
    """Each number a sentence uses that no fact it cites holds (#210). Only once the fact bank gives its facts ids:
    until then, as before, a number anywhere in your sources approves it anywhere. Headings, the contact line and
    the headline aren't claims of a measurement, and neither are dates and years. `set_aside_text` takes out of a
    sentence what the other checks set aside, such as the job's title, a letter's requisition and a denial. A denial's
    own numbers are held to the line it denies, by denial_errors, whatever the sentence cites (#326)."""
    ids = binding.fact_ids(facts)
    if not ids:
        return []
    errors = [f"{FACTS_FILE} gives the id {name!r} to more than one fact, so a citation of it can't be checked. Give each its own id."
              for name in binding.duplicate_ids(facts)]
    for row in text.splitlines():
        line = row.strip()
        if not line or (contact_line and without_citations(line).strip() == contact_line):
            continue
        for sentence in _sentences(line):
            cited = list(dict.fromkeys(CITATION.findall(sentence)))
            plain = _without_dates(set_aside_text(without_citations(sentence)))
            quoted = without_citations(sentence).strip()[:120]
            unknown = [name for name in cited if name not in ids]
            errors += [f"{label} cites [#{name}], but no fact in {FACTS_FILE} has that id: {quoted!r}" for name in unknown]
            held = [ids[name] for name in cited if name in ids]
            found = binding.unbound(plain, held)
            if not found:
                continue
            values = ", ".join(dict.fromkeys(item.text.strip() for item in found))
            # A number that could be a year, read as a count where it stands, is a year once the draft says so (#367).
            year = next((item.text.strip() for item in found if YEAR_NUMBER.fullmatch(item.text.strip())), None)
            hint = f" If {year} is a year, say so, as in \"in {year}\"." if year else ""
            if not cited:
                errors.append(f"{label} gives {values} with no fact cited: {quoted!r}. Cite the fact each comes from, as [#id].{hint}")
            elif len(unknown) < len(cited):
                names = ", ".join(f"[#{name}]" for name in cited if name in ids)
                errors.append(f"{label} cites {names} for {values}, which that fact doesn't hold: {quoted!r}. "
                              f"Cite the fact that holds it, or say only what the fact says.{hint}")
    return errors


# Every document of every ready draft is held to the same sources, so what a check reads of them alone is kept for the
# last few read (#792). A text of its own is never kept: each is read once or twice.
_sources_text = functools.lru_cache(maxsize=16)(matchable)


def check_text(
    text: str, kind: str, cfg: dict[str, Any], sources: str, company: str = "", title: str = "", contact_line: str | None = None,
    posting: str = "", blocked: list[tuple[str, str]] | None = None, requisition: list[str] | None = None,
    record: str | None = None, facts: str | None = None, terms_out: list[str] | None = None,
    confirmed: frozenset[str] | None = None, claims_out: list[str] | None = None,
    where_out: dict[str, dict[str, list[dict[str, Any]] | None]] | None = None, titles_at: dict[str, set[int]] | None = None,
    location: str = "", today: date | None = None, written_from: str = "",
) -> tuple[list[str], list[str]]:
    """Check one document's Markdown. kind is 'resume', 'letter' or 'answer', an answer to an application's own
    question, which has no name or contact line and is blocked, as a resume is, for a term your sources don't use, whether
    the posting, the job's title or the employer's name gives it. It may name the title whole, and the employer only in
    the wordings employer_forms lists (#744). posting is the job's text, when there is one.
    blocked is what blocked_patterns() gives, for sources that aren't saved yet; by default it's read from the files.
    requisition is the job's own requisition numbers, from requisitions(), which a letter may cite. record is the
    heading source's text, whose titles count as held even when it isn't an approved source. facts is the fact bank's
    own text, ids and all, for binding each number to the fact it cites; by default it's read from the workspace.
    terms_out, when given, gains each term a resume is blocked for as not in the sources, for the blocked words inbox.
    confirmed is the lines you confirmed as honest, as confirmed_lines() gives them and by default read from the
    workspace: a line that reads the same skips the title, role and win checks, and no other but tie_warnings (#417). Its numbers, terms and
    citations, and "Do not use" and "Unsupported", are checked as on any line.
    claims_out, when given, gains each title, role and win finding, the ones a confirmation can cover.
    where_out, when given, gains for each finding that lists numbers or terms the lines of `text` where the check read
    each one as flagged, {finding: {value: [{"line": n, "text": the line as written}]}}, read from the same view of the
    draft the check judged, so a line it set aside, such as the contact line or a letter's date, is never one of them.
    A value is None where the rows the check read can't be matched to the rows as written for certain (#531).
    titles_at, when given, gains for each title or win finding the numbers of the lines that claim it, counting from 1, since a
    line that only names the same title isn't blocked for it (#484). It gains nothing where the rows can't be matched.
    location is where the job is listed, whose own towns and states a letter and an answer may name (set_aside_places).
    today, when given, is the day a month still "expected" is held to (overdue_warnings).
    written_from is the posting the draft was written from, when `posting` says something else now (written_from()). Its terms
    are looked for as the posting's are, each read by itself, since a name one of them also writes in lowercase isn't one there."""
    errors, warnings = [], []
    given = text.split("\n")
    confirmed = confirmed_lines(cfg) if confirmed is None else confirmed
    # The AI usage review's fact lines among the sources, when they're called for, each with the id it's cited by.
    review_ids = aiusage.cited_text(sources)
    cited_text = matchable(text)
    # The rows that hold a line you confirmed, read as written rather than as the checks read it, so a line folded to
    # look like it, such as 3⁷ for 37, isn't it. Notes come out first, so each row is the same row in every text below.
    # A line confirmed with a place counts only where it sits (#433).
    unnoted = COMMENT.sub("", text)
    spots = confirmations.places(unnoted, kind) if confirmed else []
    marked = {i for i, row in enumerate(unnoted.split("\n")) if confirmations.covers(confirmed, confirmations.key(row), spots[i])} if confirmed else set()
    text = as_printed = printed(text)
    guard = cfg["guard"]
    blocked = blocked_patterns(cfg) if blocked is None else blocked
    label = {"resume": "Resume", "letter": "Cover letter", "answer": "Answer"}[kind]
    errors += disguises(text, label)
    # What's left that reads as a note was made one by taking a citation out. It prints as written, so its words are
    # judged like any others, and it's named, since the checks below would read past it as a note.
    for note in COMMENT.finditer(text):
        errors.append(f"{label} prints {' '.join(note.group(0).split())[:120]!r} as written: a citation inside a note's "
                      "markers stops it being a note. Take the citation out, or the note.")
        text = text.replace(note.group(0), note.group(0)[4:-3])
    blank = next((row.strip() for row in text.splitlines() if BLANK.search(row)), None)
    if blank:
        errors.append(f"{label} has an unfilled placeholder: {blank[:120]!r}")
    # The draft and everything it's compared with are read the same way.
    sources = _sources_text(sources)
    text, company, title, posting, written_from = (matchable(part) for part in (text, company, title, posting, written_from))
    employer = company  # As given: an answer is held to a long name too.
    title_as_given = title  # As given: a placeholder is looked for past the whole of a long title too.
    company, title = _as_name(company, NAME_WORDS["company"]), _as_name(title, NAME_WORDS["title"])
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # Whether each row read here is the row of the same number as written: not when a note ran across rows, say.
    read_rows = text.splitlines()
    aligned = read_rows == text.split("\n")[:len(read_rows)] and len(text.split("\n")) == len(given)

    # Nothing from the do-not-use list, anywhere.
    errors += _confidential_errors(text, blocked, label)

    # Unsupported claims, unless the sentence disclaims them before naming them.
    unsupported, disclaimed = _unsupported(text, guard["unsupported"], disclaimer_patterns(guard), label)
    errors += unsupported
    twice, disclaimed = denials(text, disclaimed, label, disclaimer_patterns(guard), unsupported)
    errors += [error for error in twice if error not in errors]

    if contact_line is None:
        contact_line = next((row for row in sources.splitlines() if row.startswith("@ ")), None)
    contact_line = matchable(contact_line).strip() if contact_line else None
    # The draft's own contact line when it isn't the approved one, most often the one from before a change in Name and
    # contact. It's blocked for that alone, rather than again for the links and numbers it holds, which were yours (#429).
    drafted_contact = None
    if kind != "answer":
        if contact_line and contact_line not in lines:
            drafted_contact = next((line for line in lines if line.startswith("@ ")), None)
            errors.append(contact_error(label, drafted_contact, contact_line))
        name_line = f"# {cfg['candidate']['name']}"
        if not any(line == matchable(name_line).strip() for line in lines):
            # Most often the name from before a change in Name and contact, which no rebuild changes (#364).
            opened = next((line for line in lines if line.startswith("# ")), None)
            errors.append(f"{label} doesn't open with '{name_line}'." + (
                f" It opens with '{opened}': if that's your name from before you changed it, change that line to "
                f"'{name_line}' with Edit on the job, or Draft again, since Check again doesn't change your drafts."
                if opened else ""))
    if kind == "letter":
        signed_wrong = signature_error(text, str(cfg["candidate"]["name"]), label)
        if signed_wrong:
            errors.append(signed_wrong)

    # Only the approved contact line itself is exempt from what follows, or the draft's own in its place, blocked above.
    # Any other line is checked, whatever it starts with.
    exempt = {line for line in (contact_line, drafted_contact) if line}
    body = "\n".join(line for line in text.splitlines() if line.strip() not in exempt)
    # The row as written that each row of the body is, for where_out.
    kept = [i for i, row in enumerate(read_rows) if row.strip() not in exempt] if aligned else None
    # And the lines you confirmed as honest, from the title, role and win checks, each left as a blank row (#417).
    # Nothing else reads this: every other check reads the body.
    claimed_text = "\n".join(UNCONFIRMED if i in marked else row for i, row in enumerate(text.split("\n")))
    claimed = "\n".join(line for line in claimed_text.splitlines() if line.strip() not in exempt)
    unbacked = unsupported_text(cfg, facts)
    vocab = _words_on_record(cfg, sources, unbacked, blocked)
    # The role is the one thing that's meant to change. The company is too, but only where a letter greets and closes:
    # named anywhere else it can read as experience ("Built data pipelines on Acme"), so a resume names it only as the
    # sources do, and a letter is warned.
    body = _set_aside_title(body, title, kind)
    if kind == "letter":
        warnings += _company_in_body(body, company, label, vocab, sources)
    elif kind == "resume" and company.strip() and not _company_named(company, vocab).search(sources):
        named = _company_named(company, vocab).search(body)
        if named:
            errors.append(f"{label} names {named.group(0)!r}, the company you're applying to. A resume names it only "
                          "where your sources do, since anywhere else it reads as your own experience there.")
    # Judged above, so its words aren't named again as terms, and a company called 3M isn't a number. An answer's is
    # judged below, once what's denied is set aside.
    if kind != "answer":
        body = set_aside(body, company)
    if kind == "letter":
        # Only a letter is dated. A date alone on a line of a resume is a claim, and its numbers are checked.
        body = DATE_LINE.sub(" ", body)
        # A letter may cite the job's requisition number, as an application form asks. It measures nothing, and only a
        # letter needs it: on a resume it would be a claim.
        body = _set_aside_requisitions(body, requisition or [])
        # Nor does the length of the meeting it asks for.
        body = set_aside_meetings(body)
    # A confidential term or a disclaimed claim has been dealt with above, so its own words aren't judged again.
    for pattern, _where in blocked:
        body = _without_mentions(pattern, body)
    for span in disclaimed:
        body = body.replace(span, " ")
    ordinary = {w.lower() for w in guard.get("ordinary_words", [])}
    employer_at: dict[str, list[int]] = {}
    maybe_employer: list[str] = []
    if kind == "answer":
        # The name of the employer applied to backs no claim, so it clears only in a wording that asks for the job (#744).
        employer_at, body = employer_forms.named(employer_forms.clear(body, employer), employer, _legal_core(employer),
                                                 sources, vocab | ordinary | ORDINARY_CAPS, maybe_employer)
        body = set_aside(body, company)

    own = own_links(sources)
    for line in lines:
        if line in exempt:
            continue
        if link(line, own):
            errors.append(f"{label} contains a link or domain that isn't yours: {line[:120]!r}")
        placeholder = _unfilled(line, title_as_given)
        if placeholder:
            errors.append(f"{label} has an unfilled placeholder: {placeholder!r}")

    held_by = sources if record is None else f"{sources}\n{matchable(confirmations.without(record))}"
    title_rows: dict[str, set[int]] = {}
    titles_found = (title_errors(claimed, held_by, guard, label, kind, title, warnings, title_rows)
                    + experience_title_errors(claimed, held_by, label, title_rows))
    claimed_at = _row_map(kept, claimed) if titles_at is not None else None
    if titles_at is not None and claimed_at is not None:
        titles_at.update({message: {claimed_at[row] + 1 for row in rows} for message, rows in title_rows.items()})
    errors += titles_found
    if claims_out is not None:
        claims_out += titles_found

    def set_aside_text(sentence: str, denials: bool = True) -> str:
        sentence = set_aside(_set_aside_title(sentence, title, kind), company)
        if kind == "letter":
            sentence = set_aside_meetings(_set_aside_requisitions(DATE_LINE.sub(" ", sentence), requisition or []))
        if not denials:
            # A denial's own numbers, read as the body's are: a confidential term is reported above.
            for pattern, _where in blocked:
                sentence = _without_mentions(pattern, sentence)
            return sentence
        for span in disclaimed:
            sentence = sentence.replace(span, " ")
        return sentence
    # A denial is set aside from the claims check, but not its numbers: a misread denial would otherwise hide both the
    # claim and its number (#284). It may use only what the line under "Unsupported" it denies holds (#326).
    denied = [(span, set_aside_text(span, denials=False)) for span in dict.fromkeys(disclaimed)]
    # A line you confirmed is held to its citations as any other is: a confirmation covers its title, not its numbers.
    if drafted_contact:
        # The draft's own contact line, blocked above, isn't held to citations either.
        cited_text = "\n".join(row for row in cited_text.split("\n") if without_citations(row).strip() != drafted_contact)
    bank = fact_bank(cfg) if facts is None else confirmations.without(facts)
    if review_ids and binding.fact_ids(bank):
        # Once the fact bank cites by id, the review's lines are cited by theirs, so their numbers can be used at all.
        bank += "\n\n" + review_ids
    errors += binding_errors(cited_text, label, bank, contact_line, set_aside_text)

    # Numbers stay as measured. Your phone number and zip code measure nothing.
    # A fiscal year is a year, "FY2018" as "fiscal 2018", in the draft and in the sources, so its digits are read as a
    # year's are (#402).
    measured, known_numbers = FISCAL_YEAR.sub(_fiscal, body), without_contact(FISCAL_YEAR.sub(_fiscal, sources))
    numbers_found = number_errors(label, measured, _numbers_given(known_numbers), "not in the fact bank")
    errors += numbers_found
    # A figure written so that its digits say something else was blocked for them, or for the O of 4O as a term. Now that it's
    # read by what it says, it still is where the sources give that only for something else (#285).
    elsewhere = figures_elsewhere(measured, known_numbers, label, None if kind == "letter" else lambda said: _novel_terms(said, vocab, ordinary))
    errors += dict.fromkeys(found.said for found in elsewhere if found.blocks)
    warnings += dict.fromkeys(found.said for found in elsewhere if not found.blocks)
    unread, counted = figure_warnings(_blanked_at(measured, elsewhere), known_numbers, label)
    warnings += unread + count_warnings(counted, known_numbers, label)
    warnings += unsupported_warnings([line for line in lines if line not in exempt], unbacked, label, set_aside_text,
                                     disclaimer_patterns(guard), unsupported)
    if kind == "resume":
        warnings += gap_warnings([line for line in lines if line not in exempt], guard["unsupported"], unbacked, label, errors)
    warnings += limit_warnings([line for line in lines if line not in exempt], _without_terms(sources, cfg), label,
                               set_aside_text, disclaimer_patterns(guard))
    if record:
        warnings += employer_warnings([row for row in cited_text.splitlines() if without_citations(row).strip() not in exempt],
                                      matchable(record), sources, bank, label, set_aside_text)
        if kind == "resume":
            warnings += role_warnings([row for row in cited_text.splitlines() if without_citations(row).strip() not in exempt],
                                      matchable(record), sources, label, set_aside_text)
    # A win your sources call less is for you to say, as a title is, so it's read without the lines you confirmed (#736).
    won = body
    if marked:
        won = set_aside_text(claimed)
        for pattern, _where in blocked:
            won = _without_mentions(pattern, won)
        warnings += _confirmed_wins([row if i in marked else UNCONFIRMED for i, row in enumerate(text.split("\n"))], set_aside_text,
                                    lambda rows: title_errors(rows, held_by, guard, label, kind, title, [], None)
                                    + experience_title_errors(rows, held_by, label), _without_terms(sources, cfg), label)
    win_rows: dict[str, set[int]] = {}
    wins_found = award_errors(won, _without_terms(sources, cfg), label, win_rows)
    if kind == "answer":
        warnings += wins_found  # An answer has no line to confirm, so a block would have no way past.
    else:
        errors += wins_found
        won_at = _row_map(kept, won)
        if titles_at is not None and won_at is not None:
            titles_at.update({message: {won_at[row] + 1 for row in rows} for message, rows in win_rows.items()})
        if claims_out is not None:
            claims_out += wins_found
    if where_out is not None and numbers_found:
        _note_numbers(where_out, label, numbers_found, measured, known_numbers, _row_map(kept, measured), given)
    errors += denial_errors(label, denied, guard["unsupported"], unbacked)

    # Specialist terms need a source. A resume can't name a skill you've never claimed, and a title
    # from a job board is no source: on a resume only the exact title was set aside above. A letter
    # names the role in its own words, and its terms only ever warn.
    # A placeholder is reported above, so "[X]" isn't named again as a term. One line at a time, as above, so a
    # bracket left open on one line and closed on a later one can't hide the words between from this check.
    # A number is judged above with its scale, so the K of 1.4K isn't read again as a term of its own, nor the O of 4O.
    # A title's words are terms like any other, warned about or not: a title the line may claim can't hide a customer's
    # name or a skill inside it, and approving a title's word lets a draft name the title, not hold it.
    named_body = body if kind == "resume" else set_aside_places(body, location)
    plain_rows = [_clean_markup(NUMBER.sub(" ", figures.without(PLACEHOLDER.sub(" ", row))).strip()) for row in named_body.splitlines()]
    plain = "\n".join(plain_rows)
    allowed = (vocabulary(f"{company} {title}") if kind == "letter" else set()) | ordinary
    fix = ". Remove them, or add them to profile/approved-terms.txt if they're true."
    novel = _novel_terms(plain, vocab, allowed)
    rows_at = _row_map(kept, body)
    if kind == "answer":
        # A title's words are asked for, as the posting's are, so one that only opens a sentence is known for a name too.
        posting = f"{posting}\nThe {title}" if title else posting
        # A word of the employer's name left on its own, as Data is of Contoso Data, is that name too.
        for word in [word for word in novel if word.lower().strip("+") in vocabulary(employer)]:
            novel.remove(word)
            employer_at[word] = [j for j, row in enumerate(plain_rows) if word in _novel_terms(row, vocab, allowed)]
        warnings += [f"{label} uses {said}, and the employer you're applying to is {_legal_core(employer)}, which your sources don't name. "
                     "Make sure the line claims nothing you haven't done." for said in maybe_employer]
        # Never told to approve the name: that would let every resume and letter claim it.
        if employer_at:
            message = (f"{label} names {', '.join(employer_at)}, the employer you're applying to, which your sources don't. "
                       "Anywhere else it can read as your own experience, so name it only in these wordings: "
                       f"{employer_forms.wordings(_legal_core(employer))}.")
            errors.append(message)
            if where_out is not None:
                where_out[message] = {said: None if rows_at is None else [_line_at(given, rows_at[j]) for j in rows]
                                      for said, rows in employer_at.items()}

    def whole_title(terms: list[str]) -> str:
        """What a term of an answer that's a word of the job's title is told: the title may be named, but only whole."""
        if kind != "answer" or not vocabulary(title) & {term.lower().strip("+") for term in terms}:
            return ""
        return f" The job's title may be named only whole{'' if _names_a_job(title) else ', between the word the, this or your and the word role'}: {title!r}."

    def note_terms(message: str, terms: list[str], flagged: Callable[[str], list[str]]) -> None:
        """Each term's rows, as the check that flagged it reads each row: its sentences end at a row's end."""
        if where_out is None:
            return
        where_out[message] = {term: None if rows_at is None else [
            _line_at(given, rows_at[j]) for j, row in enumerate(plain_rows) if term in row and term in flagged(row)]
            for term in terms}
    # An answer is never told to approve a word the posting alone uses: that would let every draft claim it (#872).
    asked_for = vocabulary(posting) | vocabulary(written_from) if kind == "answer" else set[str]()
    theirs = [term for term in novel if known_term(term.lower().strip("+"), asked_for)]
    not_yours = ". Take them out: only the posting uses them, which makes them no part of your record."
    denied_terms: list[str] = []
    if kind == "letter":
        # A gap plainly denied is what a letter is asked for, so its name is for you to read, not for another call (#871).
        said = "\n".join(plain_rows)
        denied_terms = [term for term in novel if not _claimed(_alone_in_lists(said, term), [rf"(?<!\w){re.escape(term)}(?!\w)"],
                                                               disclaimer_patterns(guard))]
        novel = [term for term in novel if term not in denied_terms]
    for terms in ([term for term in novel if term not in theirs], theirs):
        if not terms:
            continue
        message = f"{label} names terms not in your approved sources: {', '.join(terms[:15])}"
        if kind in ("resume", "answer"):
            message += not_yours + whole_title(terms) if terms is theirs else fix + whole_title(terms) + _title_term_note(plain_rows, terms)
            errors.append(message)
        else:
            warnings.append(message)
        note_terms(message, terms[:15], lambda row: _novel_terms(row, vocab, allowed))
    if denied_terms:
        message = (f"{label} says what you haven't done with {', '.join(denied_terms[:15])}, which your sources don't name. "
                   "Keep it if it's true.")
        warnings.append(message)
        note_terms(message, denied_terms[:15], lambda row: _novel_terms(row, vocab, allowed))

    if kind in ("letter", "answer") and location:
        warnings += tie_warnings(body, _without_terms(sources, cfg), location, label, [*novel, *denied_terms],
                                 confirmed_ties(as_printed, confirmations.lines_at(confirmed, confirmations.DOCUMENTS[kind]), location,
                                                set_aside_text), today)

    def copied(said: str, already: list[str]) -> list[str]:
        return list(dict.fromkeys(term for asks in (posting, written_from) if asks for term in _borrowed_terms(said, asks, vocab, allowed, already)))
    borrowed = copied(plain, [*novel, *denied_terms, *employer_at])
    if terms_out is not None and kind == "resume":
        terms_out += [term for term in [*novel, *borrowed] if term not in terms_out]
    if record and kind != "answer":
        flagged = list(novel)
        invented = number_findings(measured, known_numbers) if numbers_found else []
        besides = _besides_master(sources, cfg)
        facts_said = _without_terms(besides, cfg)
        if kind == "resume" and len(_fact_rows(facts_said)) >= FEW_FACTS:
            # What the terms and numbers checks let by, since the master is a source, and nothing else says.
            words = _words_on_record(cfg, besides, unbacked, blocked)
            unbacked_terms = _novel_terms(plain, words, allowed | vocabulary(f"{company} {title}"))
            flagged += _master_names([term for term in unbacked_terms if term not in novel], cfg, besides)
            master_numbers = {found.start for found in number_findings(measured, _evidence_besides(besides))} - {found.start for found in invented}
            warnings += master_only_warnings(flagged[len(novel):], _master_figures(measured, master_numbers, besides), label)
        rows_said = [row for row in claimed_text.splitlines() if row.strip() not in exempt]
        warnings += language_warnings(rows_said, facts_said, label, disclaimer_patterns(guard), flagged)
        if kind == "resume":  # A letter names the employer's teams and tools too, in the same places.
            warnings += swapped_warnings(rows_said, facts_said, _without_terms(sources, cfg), label, disclaimer_patterns(guard),
                                         frozenset({*allowed, *vocabulary(f"{company} {title}"), *(term.lower() for term in flagged)}))
            blocked_words = [*novel, *(found.text.strip() for found in invented)]
            judged = [*guard["unsupported"], *(pattern for pattern, _where in blocked), *(rf"(?<!\w){re.escape(said)}(?!\w)" for said in blocked_words)]
            warnings += unlike_warnings(rows_said, _without_terms(sources, cfg), label, judged)
    if borrowed:
        message = f"{label} repeats terms from the posting that aren't in your approved sources: {', '.join(borrowed[:15])}"
        # An answer is typed into the form as it is, so a term only the posting uses is a claim, as on a resume.
        if kind in ("resume", "answer"):
            message += (not_yours if kind == "answer" else fix) + whole_title(borrowed)
            errors.append(message)
        else:
            warnings.append(message)
        note_terms(message, borrowed[:15], lambda row: copied(row, novel))
    if review_ids:
        errors += review_only_errors(cited_text, label, sources, allowed, contact_line, set_aside_text)
        if kind == "resume":
            warnings += total_warnings(cited_text, sources, label)
    warnings += wording_warnings(body, kind, label)
    if today is not None:
        warnings += overdue_warnings(text, label, today)
    if kind == "answer":
        # An answer is pasted into the employer's form, so the roles it gives are held to the record as a letter's (#325).
        roles_found = prose_role_errors(claimed, cfg, record, company, title, sources, warnings)
        errors += roles_found
        if claims_out is not None:
            claims_out += roles_found
    return errors, warnings


def _row_map(kept: list[int] | None, view: str) -> list[int] | None:
    """The row as written of each row of `view`, a text check_text judged that kept the body's rows, given `kept`, the
    body's. None when they can't be matched for certain: the draft's rows weren't read as written, or a step of the
    check took a row break out."""
    if kept is None or view.count("\n") != max(len(kept) - 1, 0):
        return None
    return kept


def _line_at(given: list[str], row: int) -> dict[str, Any]:
    return {"line": row + 1, "text": given[row].strip()}


def _note_numbers(where_out: dict[str, Any], label: str, found: list[str], measured: str, known: str,
                  rows_at: list[int] | None, given: list[str]) -> None:
    """The rows of `given` each number of the findings in `found` stands on, as number_errors read `measured` for them:
    the very quantities it flagged, by their place, so a number on a line set aside before is on none."""
    rows: dict[tuple[str, str], list[int]] = {}
    for finding in number_findings(measured, known):
        at = measured.count("\n", 0, finding.start)
        if at not in rows.setdefault((finding.kind, finding.value), []):
            rows[(finding.kind, finding.value)].append(at)
    for message in found:
        kind = next((kind for phrase, kind in NUMBER_KINDS.items() if message.startswith(f"{label} {phrase} ")), None)
        if kind is None:
            continue
        where_out[message] = {(value + "%" if kind == "percent" else value): None if rows_at is None else [
            _line_at(given, rows_at[at]) for at in sorted(at_rows)] for (of, value), at_rows in sorted(rows.items()) if of == kind}


def review_only_errors(text: str, label: str, sources: str, allowed: set[str], contact_line: str | None,
                       set_aside_text: Callable[[str], str]) -> list[str]:
    """Each sentence that uses a number or term only the AI usage review's fact lines give, without stating one of
    those lines or citing it as [#ai-...]. The lines are a source for a document that calls for them, but only for what
    they say: their 168 commits don't back "cut build times by 168 minutes", nor their Claude Code "firmware written
    with Claude Code". `text` keeps its citations, `sources` holds the lines, as check_text has them."""
    base, lines = aiusage.split_source(sources)
    if not lines:
        return []
    held_base = number_evidence(without_contact(FISCAL_YEAR.sub(_fiscal, base)))
    held_all = number_evidence(without_contact(FISCAL_YEAR.sub(_fiscal, sources)))
    vocab_base, vocab_all = set(_sources_words(base)), set(_sources_words(sources))
    by_id = {aiusage.cite_id(line["id"]): line["text"] for line in lines}
    errors: list[str] = []
    for row in text.splitlines():
        line = row.strip()
        if not line or (contact_line and without_citations(line).strip() == contact_line):
            continue
        for sentence in _sentences(line):
            plain = FISCAL_YEAR.sub(_fiscal, set_aside_text(without_citations(sentence)))
            numbers = ({found.text.strip() for found in number_findings(plain, held_base)}
                       - {found.text.strip() for found in number_findings(plain, held_all)})
            words = _clean_markup(NUMBER.sub(" ", PLACEHOLDER.sub(" ", plain)))
            terms = set(_novel_terms(words, vocab_base, allowed)) - set(_novel_terms(words, vocab_all, allowed))
            if not numbers and not terms:
                continue
            said = [by_id[name] for name in CITATION.findall(sentence) if name in by_id]
            said += [found["text"] for found in lines if states_line(sentence, found["text"])]
            # What a total covers may be said with it, as "across 7 repositories", and its number backs nothing else (#507).
            said += [f"across {found['scope']}" for found in lines if found["scope"] and found["text"] in said
                     and re.search(rf"\bacross\s+{re.escape(found['scope'])}\b", plain, re.I)]
            stated = matchable(" ".join(said)).lower()
            used = [item for item in [*sorted(numbers), *sorted(terms)] if item.lower() not in stated]
            if used:
                quoted = without_citations(sentence).strip()[:120]
                errors.append(f"{label} uses {', '.join(used[:8])} from your AI usage review in a sentence that doesn't state "
                              f"its line: {quoted!r}. A number or term only the review gives counts only where the line "
                              "that gives it is stated, or cited as [#ai-...], since it measures your use of AI and "
                              "nothing else.")
    return errors


# What says how much a total covers, in the sentence that gives it: "across 7 repositories", "in all my projects".
SCOPE_SAID = re.compile(r"\b(?:across|over|in|from|spanning|among|through|between)\s+(?:(?:all|my|the|of|personal|public|other|named)\s+)*"
                        r"(?:\d+|all|both|every|several|multiple|many|two|three|four|five|six|seven|eight|nine|ten)\b[^.;,]{0,30}?"
                        r"\b(?:repos?|repositor(?:y|ies)|projects?)\b", re.I)
PROJECTS_HEADING = re.compile(r"\b(?:projects?|open[ -]source)\b", re.I)
READS_AS_ONES = "reads as the figure of that one alone"


def total_warnings(text: str, sources: str, label: str) -> list[str]:
    """A warning for each total of the AI usage review a resume states under one employer or project, where it reads as
    that one's own figure, unless its sentence says what it covers (#507). Under one is anything below an employer's or a
    role's heading, and any row of a section of projects. It never blocks."""
    totals = [line for line in aiusage.split_source(sources)[1] if line["scope"]]
    found: list[str] = []
    under = ""
    for row in text.splitlines() if totals else ():
        heading = re.match(r"(#{2,4})\s+([^|]*)", row)
        if heading:
            name = heading.group(2).strip()
            if heading.group(1) == "##":
                under = name if PROJECTS_HEADING.search(name) else ""
            elif heading.group(1) == "###" or not under:
                under = name
            continue
        for sentence in _sentences(row) if under else ():
            cited = CITATION.findall(sentence)
            line = next((line for line in totals if aiusage.cite_id(line["id"]) in cited or states_line(sentence, line["text"])), None)
            if line and not SCOPE_SAID.search(sentence):
                quoted = re.sub(r"^\s*[-*+]\s+", "", without_citations(sentence)).strip()[:120]
                found.append(f"{label} puts a total from your AI usage review under {under!r}, where it {READS_AS_ONES}: {quoted!r}. "
                             f"It covers {line['scope']}. Move it to the summary, or add \"across {line['scope']}\".")
    return list(dict.fromkeys(found))


def _title_term_note(rows: list[str], terms: list[str]) -> str:
    """What approving a term does, for the first of `terms` that's the role word of a title the draft names, as VP is of
    "the VP of Engineering": it lets a draft name the title, not claim it (#473). "" when none is: a customer's name or a
    skill inside a title, as Zephyrix is in "the Zephyrix Account Director", is a term like any other."""
    wanted = {term.lower() for term in terms}
    for row in rows:
        if not any(term in row.lower() for term in wanted):
            continue
        for phrase, _key, _start, _end, _plural in _spans(_Words(_title_line(row))):
            word = next((word for word in phrase.split() if word.lower() in wanted and _role_word(word)), None)
            if word is not None:
                title = re.sub(r"(?:'s|’s|(?<=s)'|(?<=s)’)$", "", phrase)
                return (f" Approving {word} lets a draft name the {title}, not call you one: a title is yours only where "
                        "your sources say you held it.")
    return ""


def _set_aside_title(text: str, title: str, kind: str) -> str:
    """Text with the job's own title blanked out where a draft may name it: anywhere in a letter or an answer, and only
    on a resume's headline, as what it's applying for. In a resume's bullets its words are claims like any other (#286).
    A title that names no job, such as "Kubernetes", is only its skill, so an answer names it only in "the", "this" or
    "your" ... "role" (#744): "In my Kubernetes role I ran clusters" claims it (#850)."""
    if kind == "answer" and title.strip() and not _names_a_job(title):
        return re.sub(rf"(?<!\w)(the|this|your)(\s+){re.escape(title.strip())}(?=\s+role\b)", r"\1\2 ", text, flags=re.I)
    if kind != "resume":
        return set_aside(text, title)
    return "\n".join(set_aside(row, title) if row.strip().startswith("= ") else row for row in text.split("\n"))


def _names_a_job(title: str) -> bool:
    """Whether a title has a role noun in it, "Data Engineer" and not "Data Engineering"."""
    return bool(_spans(_Words(_title_line(title))))


@functools.lru_cache(maxsize=4096)
def _title_word(word: str) -> str:
    """One word of a title as compared: lowercase, without a possessive, a short form spelled out, a plural as its
    singular. "Engineers'", "Engineer's" and "engineer" are all "engineer"; "Sr" is "senior"."""
    written = re.sub(r"^\W+|[^\w']+$", "", word.replace("’", "'"))
    word = written.lower()
    if len(written) <= 4 and written.isalpha() and written.isupper() and written.endswith("S"):
        return word  # "GPS" and "VPS" aren't "GPs" and "VPs" (#421).
    word = re.sub(r"'s$|'$", "", word)
    word = TITLE_ABBREVIATIONS.get(word, word)
    if word.endswith("s") and word[:-1] in ROLE_NOUNS:
        return word[:-1]  # "VPs", "CTOs"
    word = word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
    return TITLE_ABBREVIATIONS.get(word, word)  # "Leaders", "Dirs"


def _title_key(words: list[str]) -> tuple[str, ...]:
    return tuple(_title_word(word) for word in words)


def _plural(word: str) -> bool:
    """Whether a role noun names several people, as "Engineers" does and "Engineer's" doesn't."""
    word = re.sub(r"[^\w']+$", "", word.lower().replace("’", "'")).rstrip("'")
    key = _title_word(word)
    return word.endswith("s") and not word.endswith(("ss", "'s")) and (
        key in ROLE_NOUNS | COMPOUND_ROLES.keys() | CAPITAL_ROLES or _agent_noun(key))


def _role_noun(keys: list[str] | tuple[str, ...], k: int, raw: list[str] | tuple[str, ...] | None = None) -> bool:
    """Whether the word at k of these words, as a title compares them, is a role noun: one of ROLE_NOUNS, or one of
    COMPOUND_ROLES after a word that makes it one, as "member" after "board" (#386). Given the words as written, so is
    one of CAPITAL_ROLES in capitals, and a word shaped like a job in capitals or after a rank: "Owner of Fernway
    Analytics", "Physiotherapist", "senior physiotherapist", not "a keen cyclist" (#403). Without them, as for a title
    already known to be one, a word shaped like a job is one."""
    key = keys[k]
    if key in COMPOUND_ROLES and k > 0 and keys[k - 1] in COMPOUND_ROLES[key]:
        return raw is None or key not in THING_ROLES or any(
            word.lstrip(OPENERS)[:1].isupper() for word in raw[k - 1:k + 1]) or (k > 1 and keys[k - 2] in RANKS)
    if key in ROLE_NOUNS:
        return True
    if raw is None:
        return _agent_noun(key) or key in CAPITAL_ROLES
    capital = raw[k].lstrip(OPENERS)[:1].isupper()
    return (capital and key in CAPITAL_ROLES) or (_agent_noun(key) and (capital or (k > 0 and (
        keys[k - 1] in RANKS or keys[k - 1] in ROLE_NOUNS))))  # "senior radiographer", "clinical nurse specialist"


def _agent_noun(word: str) -> bool:
    """Whether a word as a title compares it is shaped like the name of a job: "physiotherapist", "statistician",
    "radiographer", "evangelist", not "checklist", "assist" or a word for what someone believes or enjoys (#403)."""
    return (len(word) > 5 and word.endswith(AGENT_ENDINGS) and not word.endswith(("sist", "xist"))
            and not re.search(r"[^aeioul]list$", word) and word not in NOT_AGENTS)


def _role_word(word: str) -> bool:
    """Whether a word as written is a role noun standing alone, a word for someone's job: "nurse", "Physiotherapists"."""
    return _role_noun([_title_word(word)], 0, [word])


def _title_line(line: str) -> str:
    """A line as the title check reads it: without markup, with "Sr." kept whole, and a slash or hyphen between words
    read as a space, so "Senior/Principal" and "Principal-Firmware-Engineer" are words like any others."""
    line = _clean_markup(line.strip()).replace("*", "").replace("`", "").replace("_", " ")
    line = re.sub(r"\b(Sr|Jr|sr|jr|Snr|Mgr|mgr|Mngr|Dir|Asst|Assoc|Exec|Pres|Engr|Prin)\.", r"\1", line)
    # "V.P.", "V-P" and "S.V.P." are VP and SVP, a sentence's full stop kept where one ends it (#386).
    line = re.sub(r"\b(?:([SEA])[.\-]?)?V[.\-]P\.(?=\s+(?:of|for)\b|\s*[a-z,;:)])", r"\1VP", line)
    line = re.sub(r"\b(?:([SEA])[.\-]?)?V[.\-]P\b", r"\1VP", line)
    line = re.sub(r"(?<=[A-Za-z])([—–])(?=[A-Za-z])", r" \1 ", line)  # "a manager—a director" (#397, #399)
    return re.sub(r"(?<=\w)[/\-‐‑](?=\w)", " ", line)


def _bare(word: str) -> str:
    return re.sub(r"^\W+|\W+$", "", word.lower().replace("’", "'"))


def _date_word(word: str) -> bool:
    """Whether a word is a year or a month: "2022", "March"."""
    return bool(re.fullmatch(_YEAR, word) or re.fullmatch(_MONTH, word, re.I))


# How far back a clause is read. Only its last few words decide whose a title is in a draft, and a source's clause
# longer than this approves nothing, so a long line costs no more than a short one.
CLAUSE_WORDS = 25
# How many words before a title, and how many characters after it, are read to place it. Nothing further away decides
# whose it is, so each title on a long line costs what one on a short line does (#369).
BEFORE_WORDS = 64
AFTER_CHARS = 400
_TOKEN = re.compile(r"\S+")


class _Words:
    """A line as the title check reads it, split into words once: each as written, and where it starts."""

    __slots__ = ("raw", "starts", "text")

    def __init__(self, line: str) -> None:
        self.text = _title_line(line)
        found = list(_TOKEN.finditer(self.text))
        self.raw = [match.group(0) for match in found]
        self.starts = [match.start() for match in found]

    def before(self, at: int) -> list[str]:
        """The last BEFORE_WORDS words before a place in the text, with the part of a word that starts before it, so
        the "(" of "(VP of Engineering" is a word of its own."""
        i = bisect.bisect_right(self.starts, at) - 1
        if i < 0:
            return []
        if self.starts[i] == at:
            return self.raw[max(i - BEFORE_WORDS, 0):i]
        return [*self.raw[max(i - BEFORE_WORDS + 1, 0):i], self.raw[i][:at - self.starts[i]]]

    def after(self, at: int) -> str:
        return self.text[at:at + AFTER_CHARS]


def _clause_tokens(before: list[str], limit: int = CLAUSE_WORDS) -> list[str] | None:
    """The words before a title back to the start of its clause, as written, leaving out bare punctuation; None when
    the clause runs on past `limit` words."""
    floor = max(len(before) - limit, 0)
    start = next((i + 1 for i in range(len(before) - 1, floor - 1, -1) if CLAUSE_END.search(before[i])), None)
    if start is None:
        if floor:
            return None
        start = 0
    return [word for word in before[start:] if _bare(word)]


# Finding titles. A phrase is title-shaped wherever a role noun heads it, in capitals or not: the last of a run of
# capitalized words ("Staff Firmware Engineer"), the first of one joined by "of" ("Director of Product"), a role noun
# after a rank ("senior principal firmware engineer") or after "promoted to", or a role noun in lowercase with the words
# before it that can be part of a title ("firmware director", "experienced firmware director" is "firmware director"),
# or with "of" after a head such as director ("director of firmware", "vp of engineering") (#352). A role noun alone is a
# title in capitals ("as Director"), as an abbreviation ("CTO"), or after a word that claims it ("served as director").
# A name after a title isn't part of it ("Staff Engineer Priya Shah"), and neither is a word that only describes ("Seasoned").

# Heads that a title names its field after with "of" in any case, "Director of Firmware", "head of firmware", and the
# fewer it can follow "for": "VP for Engineering". After any other, "for" goes on to something else: "Manager for
# Northbridge Robotics".
OF_HEADS = {"director", "head", "vp", "svp", "evp", "avp", "president", "chief", "officer", "manager", "dean", "chairman",
            "chairwoman", "chairperson", "chair", "professor", "lecturer"}
# Abbreviations that are titles on their own.
VP_HEADS = {"vp", "svp", "evp", "avp"}
FOR_HEADS = VP_HEADS | {"director", "officer", "president"}
ACRONYM_TITLES = VP_HEADS | {"cto", "ceo", "coo", "cfo", "cio", "ciso", "cpo", "cmo", "cso", "cdo", "cro", "swe", "sde"}
# Words ending in -ed or -ing that are part of a title rather than verbs or descriptions: "Acting Firmware Director".
TITLE_PARTICIPLES = {"acting", "managing", "founding", "consulting", "visiting", "supervising", "presiding", "operating",
                     "distinguished", "embedded", "certified", "licensed", "registered", "chartered", "qualified",
                     "accredited", "engineering", "marketing", "accounting", "training", "testing", "staffing",
                     "programming", "computing", "networking", "manufacturing", "planning", "sourcing", "advanced",
                     "applied", "integrated", "automated", "distributed", "assisted", "employed",
                     # "the billing operations manager" (#418).
                     "billing", "purchasing", "invoicing", "pricing", "publishing", "advertising", "banking", "lending",
                     "underwriting", "fundraising", "ticketing", "catering", "housekeeping", "nursing"}
# Words that describe whoever holds a title without being part of it: "Seasoned firmware director" is a firmware
# director.
DESCRIPTORS = {"experienced", "seasoned", "accomplished", "versatile", "veteran", "skilled", "dedicated", "proven",
               "passionate", "pragmatic", "hands", "motivated", "talented", "successful", "trusted", "respected",
               # Words that praise, which no title holds: "a strong engineer", "a natural leader" (#386).
               "strong", "natural", "effective", "collaborative", "servant", "thoughtful", "empathetic", "inspiring",
               "visionary", "humble", "great", "good", "excellent", "capable", "competent", "confident", "creative",
               "curious", "driven", "reliable", "hardworking", "genuine", "solid", "steady", "calm", "decisive", "born",
               "true", "real", "better", "best", "stronger", "strongest"}
# Words a title in lowercase never holds: they end it, or start what comes before it.
TITLE_STOPS = {"the", "a", "an", "and", "or", "nor", "to", "with", "on", "in", "at", "by", "from", "as", "that", "who",
               "which", "is", "was", "of", "for", "you", "i", "we", "they", "he", "she", "it", "whom", "this", "these",
               "those", "my", "our", "your", "their", "his", "her", "its", "since", "during", "until", "across", "over",
               "into", "through", "after", "before", "while", "when", "where", "because", "but", "so", "if", "than",
               "then", "now", "also", "just", "are", "were", "will", "would", "can", "could", "should", "has", "have",
               "had", "be", "been", "being", "am", "me", "us", "not", "no", "never", "each", "every", "all", "both",
               "per", "via", "about", "under", "among", "between", "within", "without", "toward", "towards", "up",
               "out", "off", "down", "back", "later", "once", "some", "any", "many", "most", "more", "other", "another",
               "such", "same", "only", "even", "very", "too", "again", "still", "yet", "ever", "there", "here", "what",
               "alongside", "beside", "besides", "behind", "against", "around", "beyond", "near", "throughout", "upon",
               "onto", "despite", "except", "like", "unlike", "versus", "vs", "amongst", "amid", "amidst", "till",
               "rather", "instead", "whether", "though", "although", "unless", "whereas", "merely", "simply", "solely"}
# Nouns that a role noun can stand in front of to name a kind of thing, not a title: "developer tools", "the Battery
# Manager module", "Staff Engineer hiring panel".
COMPOUND_FOLLOWERS = {
    "tool", "tools", "tooling", "experience", "productivity", "platform", "platforms", "portal", "docs",
    "documentation", "onboarding", "hiring", "interview", "interviews", "interviewing", "panel", "panels", "loop",
    "loops", "rubric", "rubrics", "ladder", "ladders", "track", "tracks", "program", "programs", "programme",
    "community", "communities", "guild", "chapter", "forum", "council", "offsite", "sync", "syncs", "standup",
    "meeting", "meetings", "review", "reviews", "feedback", "survey", "surveys", "training", "handbook", "guide",
    "guides", "workflow", "workflows", "handoff", "handoffs", "module", "modules", "service", "services", "api",
    "apis", "sdk", "console", "dashboard", "dashboards", "app", "apps", "account", "accounts", "access",
    "certification", "certifications", "exam", "exams", "course", "courses", "bootcamp", "conference", "summit",
    "pool", "bench", "time", "times", "count", "start", "candidate", "candidates", "pipeline", "pipelines", "job",
    # "partner network", "partner teams" (#386).
    "network", "networks", "ecosystem", "company", "companies", "organization", "organizations", "integration",
    "integrations", "agreement", "agreements", "relationship", "relationships", "team", "teams",
    # "the machine operator interface", "a technical editor plugin", "the ward clerk rota", "the data scientist
    # workbench" (#403).
    "interface", "interfaces", "hmi", "ui", "plugin", "plugins", "extension", "extensions", "system", "systems", "form",
    "forms", "rota", "rotas", "workbench", "workbenches", "checklist", "checklists", "template", "templates", "screen",
    "screens", "page", "pages", "widget", "widgets", "database", "databases", "queue", "queues", "bot", "bots",
    # "a large teacher model" (#421).
    "model", "models",
}
# Phrases a role noun heads that name no one's title: "the industry leader in warehouse robots" (#386).
NOT_TITLES = {("industry", "lead"), ("market", "lead"), ("thought", "lead"), ("category", "lead"), ("world", "lead"),
              ("global", "lead")}
# A word or two after a title that name the role itself, so that what's said of them is said of the title: "assumed the VP
# of Engineering role", "the VP of Engineering duties".
ROLE_WORDS = {"role", "roles", "title", "titles", "position", "positions", "job", "post", "seat", "hat", "mantle",
              "level", "slot", "chair", "office", "spot", "function", "rank", "grade", "band", "duties",
              "responsibilities", "remit", "mandate", "portfolio", "capacity", "vacancy", "opening", "promotion"}


def _ends_phrase(token: str) -> bool:
    """Whether a word as written ends with punctuation that ends a title: "director," or "director."."""
    return bool(re.search(r"[^\w'’+]$", token))


def _verb_like(word: str) -> bool:
    """Whether a bare word reads as a verb said of someone: "approved", "built", "signs". A word ending in -ing is
    left out, since alone it says nothing of anyone: "leading", "reporting"."""
    if word in FINITE_VERBS:
        return True
    return len(word) > 4 and word.endswith("ed") and word not in ED_WORDS


def _thing_follows(following: list[str], lead: str = "") -> bool:
    """Whether the words after a role noun make it name a kind of thing, as COMPOUND_FOLLOWERS do: "developer tools",
    "the Battery Manager module". "Job" does unless "the" or "my" comes before the title, `lead`, and no other noun
    after it, so "the Test Engineering Manager job went to me" and "took the Test Engineering Manager job." name the
    title, while "a Test Engineering Manager job" and "the Data Engineer job posting" don't (adv-next)."""
    if not following or _bare(following[0]) not in COMPOUND_FOLLOWERS:
        return False
    if _bare(following[0]) != "job" or _bare(lead) not in ("the", "my", "that", "this", "her", "his", "their"):
        return True
    if _ends_phrase(following[0]) or len(following) == 1:
        return False
    word = _bare(following[1])
    return not (word in TITLE_STOPS or _verb_like(word) or word in IRREGULAR_VERBS)


# Verbs that make a clause of their own, said of whoever comes before them.
FINITE_VERBS = {
    "was", "were", "is", "are", "am", "be", "been", "has", "have", "had", "did", "does", "do", "will", "would", "can",
    "could", "should", "may", "might", "must", "shall", "became", "become", "becomes", "made", "makes", "took", "takes",
    "gave", "gives", "built", "builds", "wrote", "writes", "ran", "runs", "met", "meets", "told", "tells", "sent",
    "sends", "said", "says", "saw", "sees", "got", "gets", "kept", "keeps", "left", "leaves", "brought", "brings",
    "taught", "teaches", "found", "finds", "won", "wins", "chose", "chooses", "drove", "drives", "thought", "thinks",
    "knew", "knows", "went", "goes", "came", "comes", "put", "puts", "let", "lets", "held", "holds", "hired", "hires",
    "led", "leads", "signs", "approves", "owns", "reviews", "wants", "needs", "asks", "helps", "mentors", "manages",
    "pays", "paid", "sat", "sits", "stood", "stands", "spoke", "speaks", "bought", "buys", "heard", "hears",
}
# Words ending in -ed that describe rather than say what anyone did: "on automated test rigs", "focused on launches".
ED_WORDS = {"automated", "embedded", "distributed", "integrated", "advanced", "based", "focused", "skilled",
            "experienced", "certified", "dedicated", "related", "combined", "extended", "limited", "unified",
            "connected", "regulated", "mixed", "shared", "assisted", "accelerated", "varied", "detailed", "expanded",
            "specialized", "specialised", "versed", "trained", "located", "seasoned", "accomplished", "credited",
            "outsourced", "unmanned", "networked", "licensed", "registered", "chartered", "qualified",
            "named", "titled", "designated", "appointed", "elected", "promoted", "acting", "interim", "red", "need"}


def _title_end(words: list[str]) -> int:
    """How many words of a run of capitalized words, from its first, are a title: up to its last role noun with a level
    after it, or all of the run where "of" joins a field to a role noun ("Director of Product"), "for" to a head such
    as VP ("VP for Engineering") or nothing at all to VP ("VP Engineering"). A name after the role noun isn't part of
    the title: "Staff Engineer Priya Shah". 0 when no role noun heads it."""
    keys = [_title_word(word) for word in words]
    end = 0
    for i, key in enumerate(keys):
        if not _role_noun(keys, i, words):
            continue
        end = i + 1
        following = keys[i + 1] if i + 1 < len(keys) else ""
        if following == "of" or (following == "for" and key in FOR_HEADS) or (following and key in VP_HEADS
                                                                            and following not in ROLE_NOUNS):
            return len(words)
    if end and end < len(words) and LEVEL.fullmatch(words[end]):
        end += 1
    return end


def _leads_title(word: str) -> bool:
    """Whether a capitalized word opening a run of them stands before its title rather than in it: "As", "Former",
    "The", or a verb or description opening a sentence, as "Mentored" or "Seasoned"."""
    bare = _bare(word)
    if _title_word(word) in TITLE_LEADS | OTHERS or bare in DESCRIPTORS or bare in ATTRIBUTIONS:
        return True
    if bare in RANKS or bare in TITLE_PARTICIPLES or _role_word(word):
        return False
    return (len(bare) > 4 and bare.endswith(("ed", "ing"))) or bare in IRREGULAR_VERBS or bare in FINITE_VERBS


# Words for a span of time, which no title holds.
TIME_SPANS = {"year", "years", "month", "months", "week", "weeks", "day", "days", "decade", "decades"}


def _modifier(raw: list[str], k: int) -> bool:
    """Whether the word at k can stand in a title before its role noun: "firmware" in "firmware director", but not
    "an", "former", "experienced", "led" or a number."""
    token = raw[k]
    bare = _bare(token)
    if not bare or _ends_phrase(token) or not re.search(r"[a-z]", bare) or any(c.isdigit() for c in bare):
        return False
    if bare.endswith("'s") or _possessive(token):
        return False  # "Lin's manager", "the team's director", "other teams' managers": whose it is, not a word of it.
    if bare in TITLE_STOPS | NUMBER_WORDS | QUANTITIES or _title_word(token) in TITLE_LEADS | OTHERS or bare in DESCRIPTORS:
        return False
    if bare in TIME_SPANS:
        return False  # "10 years VP of Engineering experience", "six years matron experience" (#421)
    if bare == "lead" and k and _bare(raw[k - 1]) in LEAD_AS_VERB:
        return False  # "would lead firmware engineer hiring"
    if bare in RANKS or bare in TITLE_PARTICIPLES:
        return True
    return not (len(bare) > 4 and bare.endswith(("ed", "ing"))) and bare not in IRREGULAR_VERBS | FINITE_VERBS


def _single_title(raw: list[str], i: int) -> bool:
    """Whether a role noun standing alone is a title: an abbreviation such as CTO, one capitalized inside a sentence ("as
    Director", "the Director approved"), or one that opens a sentence, follows a word claiming it or is joined to a
    title by "and", with nothing after it that it could be a verb for: "Director at Northbridge Robotics", "served as
    director", "was its director", "former director", "software lead and director", but not "Lead firmware reviews"
    or "promoted to lead the team". A name after it isn't a title: "Fellow Robotics"."""
    token = raw[i].strip("([{\"'“‘")
    following = raw[i + 1] if i + 1 < len(raw) and not _ends_phrase(raw[i]) else ""
    if following[:1].isupper() and not LEVEL.fullmatch(following) and not _dated(_bare(following)) and _bare(
            following) not in ("i", "we"):
        return False
    if _title_word(token) in ACRONYM_TITLES:
        return True
    if _possessive(raw[i]) and _bare(following) in TAKEN_ROLES:
        return True  # "took over the director's duties", "filled the director's shoes": the role itself (#376).
    if _plural(raw[i]) and SELF_AMONG.match(" ".join(raw[i + 1:i + 4])):
        return True  # "Directors such as myself", "the directors, myself included": the candidate among them (#397).
    if _self_among(raw, i):
        return True
    opens = not i or bool(re.search(r"[.!?:;]$|^[-*•–—]$|^\d+[.)]$", raw[i - 1]))
    named = _named_in_capitals(token)
    if token[:1].isupper() and not opens and not named:
        return True
    if _title_word(token) in CAPITAL_ROLES:
        return False  # "Member of the platform team" opening a line (#403).
    if _bare(token) in GENERIC_ROLES and _bare(following) not in ("at", "of") and not (token[:1].isupper() and not following):
        # "a natural leader", "a partner to product teams", "Partner teams shipped ...", not "a partner at Globex" or
        # "Partner, Globex Automation" (#386).
        return False
    if not opens and not token[:1].isupper() and _taken_from(raw, i):
        return True  # "When Ana Price, the matron, left, I replaced her" (#454)
    if not opens:
        # Past what says whose it is or praises it, back to the word before: "as its director", "became the team's
        # director", "served as a strong director" (#386).
        # And past a word for when or how it was held, unless a comma sets it apart: "was always a director", "was once a
        # director", "wasn't always a director", "only ever a director", "was not yet a director", but "never a manager,
        # always a director" (#419).
        k, owned = i - 1, False
        while k > 0 and i - k <= 8 and not _ends_phrase(raw[k]):
            bare = _bare(raw[k])
            if bare in DETERMINERS or _possessive(raw[k]):
                owned = owned or _possessive(raw[k])
            elif _between(bare) and not _ends_phrase(raw[k - 1]):
                pass
            elif not (owned and (_describes(bare) or bare in QUANTITIES)) and bare not in DESCRIPTORS and (
                    bare not in JOB_DESCRIBERS or bare == "former"):
                break  # Past "the robotics team's", "both teams'" and "a practising" to the word before (#421).
            k -= 1
        cue = _bare(raw[k])
        # After "a" or "the" opening a sentence: "A director." after "Not a manager." (#419).
        start = -1 if k == 0 and cue in DETERMINERS else k
        opened = start < i - 1 and all(_bare(word) in DETERMINERS for word in raw[start + 1:i]) and (
            start < 0 or bool(re.search(r"[.!?]$|^[-*•–—]$|^\d+[.)]$", raw[start])))
        # "software lead and director", "a manager, a director or a VP": one of a list of titles (#419).
        joined = (cue in ("and", "or", "&") and k > 0 and _role_word(raw[k - 1])) or (
            raw[k].endswith(",") and _role_word(raw[k]) and (k == i - 1 or (
                i + 1 < len(raw) and not raw[i].endswith((".", ";", ":", "!", "?"))
                and _bare(raw[i + 1]) in ("or", "nor", "and"))))
        # "never a people manager, but a director", and what a dash, colon, semicolon, bracket or comma sets after a
        # denial: "Not a manager—a director", "Not a manager: a director", "Not a manager (a director)", "Not a manager,
        # a director", but not "never a manager, a director or a VP", which denies each (#376, #399, #419).
        marked = raw[k] in ("—", "–", "-") or raw[k].endswith((":", ";", "—", "–")) or any(
            token[:1] in "([" for token in raw[k + 1:i + 1]) or (
                raw[k].endswith(",") and _role_word(raw[k]) and not raw[i].endswith(",")
                and _bare(following) not in ("or", "nor"))
        instead = (cue in INSTEAD or marked) and any(_bare(word) in NOT_HELD | {"no", "nothing"}
                                                     or _bare(word).endswith("n't") for word in raw[max(k - 8, 0):k + 1])
        # A negative, "no longer" or "less than" before it leaves the line's reading to say whether it's denied: "not a director"
        # is, "not a director anymore", "no longer a director" and "never less than a director" aren't (#399).
        negated = cue in NOT_HELD or cue.endswith("n't") or (cue == "longer" and k > 0 and _bare(raw[k - 1]) == "no") or (
            cue == "than" and k > 0 and _bare(raw[k - 1]) in ("less", "more", "rather", "other"))
        # "rose to director", "moved up into director", "made me director" (#399), "more of a director", "less a manager
        # than a director" (#419).
        moved = k > 0 and ((cue in ("to", "into") and _bare(raw[k - 1]) in MOVES | MOVE_PARTICLES)
                           or (cue == "me" and _bare(raw[k - 1]) in NAMING_VERBS)
                           or (cue in ("both", "all") and _bare(raw[k - 1]) in SINGLE_CUES)  # "we were both directors"
                           # "The finance analysts and I, all directors, ..." (#424)
                           or (cue in ("both", "all") and raw[k - 1].endswith(",") and _bare(raw[k - 1]) in SELF_WORDS)
                           or (cue == "of" and _bare(raw[k - 1]) in DEGREES)
                           or (cue == "than" and any(_bare(word) == "less" for word in raw[max(k - 6, 0):k - 1])))
        # One that may be a name is a title after a word claiming it, as a role noun in lowercase is, or after "the", "a" or
        # a possessive: "replaced the Radiographer", "My GP", not "integrated Cartographer" or "in Todoist" (#421).
        fronted = named and any(_bare(word) in DETERMINERS or _possessive(word) for word in raw[k:i])
        if not (cue in SINGLE_CUES or joined or instead or negated or moved or opened or fronted):
            return False
        # After "as" said of a job, or "being", what follows says what it did: "My years as a sonographer taught me
        # patience", "Being a director taught me calm" (#421).
        served = (cue == "as" and _job_as(raw, k)) or cue == "being"
        # "As a doctor I learned to triage", with no comma after the title (#421).
        led = cue == "as" and (k == 0 or bool(re.search(r"[.!?:;]$|^[-*•–—]$|^\d+[.)]$", raw[k - 1])))
    elif not token[:1].isupper():
        return False
    else:
        served = led = False
    word = _bare(following)
    if word in ("at", "by") and i + 2 < len(raw) and raw[i + 2][:1].islower() and _bare(raw[i + 2]) in ("heart", "nature"):
        return False  # "a scientist at heart", "a strategist by nature": what someone is like (#421).
    return (not word or word in PREPOSITIONS | SINGLE_AFTER | HELD_AFTER_ALL or _dated(word) or (served and _verb_like(word))
            or (led and word in ("i", "we")))


def _taken_from(raw: list[str], i: int) -> bool:
    """Whether a role noun after "the", "our" or a possessive names someone who left the role, with the line saying the
    candidate took it over: "When the matron left, I replaced her", "When Ana Price, the matron, left, I took the role",
    "When the matron, Ana Price, left, I took the role" (#454)."""
    if not i or not (_bare(raw[i - 1]) in DETERMINERS or _possessive(raw[i - 1])):
        return False
    rest = " " + " ".join(raw[i + 1:i + 1 + CLAUSE_WORDS])
    return _taken_over(rest) or (raw[i].endswith(",") and _taken_over("," + rest))


def _self_among(raw: list[str], i: int) -> bool:
    """Whether a role noun names people the line puts the candidate among: "my fellow directors", "Other directors and
    I", "Like the other directors, I ...", "I was one of three directors", "As one of three directors", "I was among the
    directors" (#424)."""
    m, peer = i - 1, ""
    while m >= 0 and i - m <= 4 and not _ends_phrase(raw[m]) and (
            _bare(raw[m]) in DETERMINERS | QUANTITIES | NUMBER_WORDS | PEERS or _bare(raw[m]).isdigit()):
        peer = peer or (_bare(raw[m]) if _bare(raw[m]) in PEERS else "")
        m -= 1
    if peer in ("fellow", "peer"):
        return True
    following = [_bare(word) for word in raw[i + 1:i + 3]]
    if peer == "other" and not _ends_phrase(raw[i]) and following[:1] in (["and"], ["&"]) and following[1:] in (
            ["i"], ["me"], ["myself"]):
        return True  # "Other directors and I"
    if peer == "other" and m >= 0 and _bare(raw[m]) in ("like", "unlike") and raw[i].endswith(",") and following[:1] and (
            following[0] in FIRST_PERSON):
        return True  # "Like the other directors, I ...", "Unlike other directors, I ..."
    if not _plural(raw[i]) or m < 1:
        return False
    if _bare(raw[m]) in ("among", "amongst"):
        return _self_cued(raw, m - 1)  # "I was among the directors"
    return _bare(raw[m]) == "of" and _bare(raw[m - 1]) == "one" and m > 1 and _self_cued(raw, m - 2)


def _self_cued(raw: list[str], k: int) -> bool:
    """Whether the word at k makes the candidate what follows it: "As", opening its sentence, "I'm", "being", or "was",
    "am" or "been" said of the candidate (#424)."""
    cue = _bare(raw[k])
    if cue == "as":
        return k == 0 or bool(re.search(r"[.!?:;]$|^[-*•–—]$|^\d+[.)]$", raw[k - 1]))
    return cue in ("i'm", "being") or (cue in ("was", "am", "been") and _said_of_self(raw, k))


def _named_in_capitals(token: str) -> bool:
    """Whether a role noun in capitals may be a name, or name a thing: a word only shaped like a job, as "Cartographer"
    and "Todoist" are, or one in capitals throughout that isn't a short form for a title alone, as "GP" in "GP
    surgeries" isn't (#421)."""
    key = _title_word(token)
    word = re.sub(r"^\W+|[^\w']+$", "", token)
    return (_agent_noun(key) and key not in ROLE_NOUNS) or (len(word) > 1 and word.isupper() and key not in ACRONYM_TITLES)


# Words for when or how a title was held, which may stand between it and what claims it: "was always a director", "was
# once a director", "only ever a director", "wasn't always a director", "was not yet a director" (#419).
BETWEEN = {"always", "ever", "once", "also", "then", "later", "eventually", "finally", "still", "yet", "already", "now",
           "really", "actually", "truly", "first", "soon", "even", "just", "only", "too", "again", "long", "since"}


def _between(word: str) -> bool:
    return word in BETWEEN or (_adverb(word) and word not in LY_NOUNS)


# Words in -ly that aren't adverbs: "my family", "the assembly", "a friendly director".
LY_NOUNS = {"family", "assembly", "anomaly", "monopoly", "butterfly", "italy", "july", "belly", "jelly", "holly",
            "bully", "rally", "ally", "supply", "reply", "early", "daily", "weekly", "monthly", "yearly", "quarterly",
            "nightly", "hourly", "elderly", "friendly", "lovely", "lonely", "lively", "costly", "orderly", "likely"}


# Words before "of a" that make what follows a claim: "more of a director", "something of a director" (#419).
DEGREES = {"more", "less", "bit", "something", "kind", "sort", "lot", "much"}


# Words after a role noun that put the candidate among those it names: "such as myself", "like me", "myself included".
SELF_AMONG = re.compile(r"(?:such\s+as|like|including|incl\.?|among\s+them)\s+(?:me|myself|us|ourselves)\b|"
                        r"(?:me|myself|us|ourselves)\s+(?:included|among\s+them)\b", re.I)


# Role nouns that alone, in lowercase, name no title unless "at" or "of" follows: "a natural leader", "a partner to
# product teams", but "a partner at Globex Automation" (#386).
GENERIC_ROLES = {"leader", "leaders", "partner", "partners", "chair", "chairs", "principal", "principals", "specialist",
                 "specialists"}
# Words after which a role noun alone, in lowercase, is claimed: "served as director", "became director".
SINGLE_CUES = {"as", "became", "become", "becoming", "named", "appointed", "elected", "was", "am", "were", "been",
               "remained", "former", "formerly", "ex", "made", "titled", "designated", "i'm", "being"}
# Words after a role noun alone that leave it a title: "director and ...", "not a director anymore" (#399).
SINGLE_AFTER = {"and", "or", "by", "until", "anymore", "again", "now", "then", "yet", "too", "either", "already", "today",
                "than", "there", "here"}
# Words that, after a denial, say what was held instead: "never a people manager, but a director", "not a manager, only
# a director", "not only an engineer but also a director" (#376).
INSTEAD = {"but", "only", "just", "merely", "simply", "solely", "rather", "instead", "also", "always"}


def _word_titles(words: _Words, covered: set[int]) -> Iterator[tuple[list[str], int, int, int]]:
    """Titles headed by a role noun in any case, other than those in a run of capitals already read: each as its words as
    written, where its first word starts, where its last word ends, and its head word's index in it."""
    raw = words.raw
    count = len(raw)
    for i, token in enumerate(raw):
        if i in covered or not (_role_noun([_title_word(raw[i - 1]) if i else "", _title_word(token)], 1,
                                           [raw[i - 1] if i else "", token])
                                or (_agent_noun(_title_word(token)) and (_job_cued(raw, i) or _taken_from(raw, i)))
                                or (i > 0 and _title_word(token) in THING_ROLES
                                    and _title_word(raw[i - 1]) in COMPOUND_ROLES[_title_word(token)]
                                    and _job_cued(raw, i, i - 1))):
            continue
        if _title_word(token) == "principal" and i + 1 < count and not _ends_phrase(token) and _modifier(raw, i + 1):
            continue  # "senior principal firmware engineer" is headed by "engineer", "principal investigator" by none.
        begin = i
        # A word that opens a bracket opens the title too: "data engineers (tech lead" is "tech lead" (#376). One that may
        # be a name takes only a rank before it: "senior Radiographer", not "integrated Cartographer" (#421).
        named = token[:1].isupper() and _named_in_capitals(token)
        while begin > 0 and i - begin < 5 and raw[begin][:1] not in OPENERS and _modifier(raw, begin - 1) and not (
                named and _bare(raw[begin - 1]) not in RANKS):
            begin -= 1
        end = i + 1
        if not _ends_phrase(token) and end < count:
            if LEVEL.fullmatch(raw[end]):
                end += 1
            elif _bare(raw[end]) == "associate" and not _plural(token):
                end += 1  # "physician associate", "nurse associate" (#421)
            elif (begin == i and end + 1 < count and not _ends_phrase(raw[end])
                  and ((_bare(raw[end]) == "of" and _title_word(token) in OF_HEADS)
                       or (_bare(raw[end]) == "for" and _title_word(token) in FOR_HEADS))):
                # "director of firmware", "vp of engineering", "head of the firmware group". After words of its own,
                # "of" goes on to something else: "acting firmware director of the robotics group".
                k = end + 1
                if _bare(raw[k]) == "the" and not _ends_phrase(raw[k]) and k + 1 < count:
                    k += 1
                m = k
                # "For" a while is how long, not a field: "director for long", "director for three years" (#419). Nor
                # is the experience a title gives: "10 years VP of Engineering experience" (#421).
                while m < count and m - k < 4 and _complement(raw[m]) and not (
                        _bare(raw[end]) == "for" and _bare(raw[m]) in HELD_AFTER_ALL | NUMBER_WORDS | QUANTITIES) and not (
                        raw[m][:1].islower() and _bare(raw[m]) in ("experience", "background", "expertise", "tenure")):
                    m += 1
                    if _ends_phrase(raw[m - 1]) or _bare(raw[m - 1]).endswith("'s"):
                        break
                if m > k:
                    end = m
        if (end < count and not _ends_phrase(raw[end - 1]) and not _possessive(raw[end - 1])
                and _role_noun([_title_word(raw[end - 1]), _title_word(raw[end])], 1, [raw[end - 1], raw[end]])):
            continue  # "senior nurse" of "the senior nurse practitioner": the title the next word heads (#403).
        if end - begin == 1 and not _single_title(raw, i):
            continue
        if (not _ends_phrase(raw[end - 1]) and end < count and _thing_follows(raw[end:end + 2], raw[begin - 1] if begin else "")
                and not _bare(raw[end - 1]).endswith("'s")):
            continue  # "developer tools", "Battery Manager module"
        if (not _ends_phrase(raw[end - 1]) and end + 1 < count and not _ends_phrase(raw[end])
                and _bare(raw[end + 1]) in COMPOUND_FOLLOWERS and _describes(_bare(raw[end]))
                and not _bare(raw[end]).endswith("ing") and not any(word[:1].isupper() for word in raw[begin:end])):
            continue  # "the patient advocate referral form", "the ward clerk rota tool" (#403)
        first = raw[begin]
        start = words.starts[begin] + len(first) - len(first.lstrip("([{\"'“‘"))
        finish = words.starts[end - 1] + len(re.sub(r"[^\w'’+]+$", "", raw[end - 1]))
        yield raw[begin:end], start, finish, i - begin


def _job_cued(raw: list[str], i: int, begin: int | None = None) -> bool:
    """Whether the words around the one at i, in a title that starts at begin, say it's a job: "worked as a
    radiographer", "trained as a sonographer", "became a typist", "was a radiographer at Larkmoor Hospitals Trust",
    "worked as a machine operator", "My years as a sonographer", not "as a keen pianist" or "am a pianist and a data
    analyst" (#403, #421)."""
    begin = i if begin is None else begin
    k = begin - 1
    # Back past "a" or "the", a word for when, and what describes whoever holds it: "a qualified optometrist", "once an
    # experienced anaesthetist" (#421).
    while k > 0 and begin - k <= 4 and (_bare(raw[k]) in ("a", "an", "the") or _bare(raw[k]) in DESCRIPTORS | JOB_DESCRIBERS
                                        or _between(_bare(raw[k]))) and not _ends_phrase(raw[k - 1]):
        k -= 1
    cue = _bare(raw[k]) if 0 <= k < begin else ""
    # A title, as "technical writer" or "anaesthetist" is, is a job wherever the candidate is what it names: "As a
    # technical writer, I ...", "I was a machine operator", "I'm a technical writer", "As an anaesthetist, I ...", "I am
    # an optometrist", "I'm an epidemiologist by training", "I have been a phlebotomist" (#421).
    opens = k == 0 or _ends_phrase(raw[k - 1]) or bool(re.fullmatch(r"[-*•–—]|\d+[.)]", raw[k - 1]))
    if k < begin - 1 and (cue in ("i'm", "i've", "being") or (cue == "as" and opens) or (
            cue in ("was", "am", "been") and _said_of_self(raw, k))):
        return True
    if cue in ("was", "were", "am", "is", "been", "be") and k < begin - 1:
        if k > 0 and _bare(raw[k - 1]) in ("it", "this", "that", "which", "there"):
            return False  # "It was a capacity planner for the fleet": a thing.
        following = _bare(raw[i + 1]) if i + 1 < len(raw) and not _ends_phrase(raw[i]) else ""
        return following in ("at", "for", "with", "in", "on", "from", "until", "since", "between")
    return cue in ("became", "become", "becoming") or (cue == "as" and _job_as(raw, k))


def _job_as(raw: list[str], k: int) -> bool:
    """Whether the word before "as" at k makes what follows it a job: "worked as", "my years as", not "at the same time
    as" or "as many years as" (#421)."""
    before = _bare(raw[k - 1]) if k > 0 else ""
    return (before in JOB_AS or _date_word(before)) and not (k > 1 and _bare(raw[k - 2]) in ("same", "as", "so", "many",
                                                                                            "much"))


def _said_of_self(raw: list[str], k: int) -> bool:
    """Whether the word at k, as "was" or "been", is said of the candidate: "I was", "I have been", "I've also been"."""
    m = k - 1
    while m > 0 and k - m <= 3 and (_bare(raw[m]) in ("have", "had") or _between(_bare(raw[m]))) and not _ends_phrase(
            raw[m - 1]):
        m -= 1
    return m >= 0 and _bare(raw[m]) in FIRST_PERSON | {"having"} and not _ends_phrase(raw[m])


# Words before "as" that make what follows a job: "worked as", "trained as", "my role as", "my years as", "spent six
# years as", "came in as" (#421).
JOB_AS = {"worked", "working", "work", "works", "employed", "served", "serving", "hired", "trained", "training",
          "qualified", "qualifying", "job", "career", "role", "position", "post", "started", "began", "retrained",
          "practised", "practiced", "practising", "practicing", "registered", "licensed", "certified", "promoted",
          "appointed", "named", "moonlighted", "freelanced", "freelancing", "contracted", "temped", "acted", "acting",
          "functioned", "functioning", "years", "year", "months", "decade", "decades", "days", "time", "stint", "spell",
          "tenure", "experience", "background", "living", "joined", "rejoined", "returned", "stayed", "remained",
          "continued", "doubled", "doubling", "in", "on", "back"}
# Words before a job that describe whoever holds it as working in it: "a qualified optometrist", "a practising
# anaesthetist", "a retired firefighter" (#421).
JOB_DESCRIBERS = {"qualified", "registered", "licensed", "certified", "chartered", "accredited", "trained", "practising",
                  "practicing", "professional", "retired", "former", "locum", "freelance", "trainee", "student",
                  "apprentice"}


# What a word that opens a bracket or a quote starts with.
OPENERS = "([{\"'“‘"


def _complement(token: str) -> bool:
    """Whether a word can be part of the field after "director of": "firmware", "Engineering", not "the" or "2020"."""
    bare = _bare(token)
    return (bool(bare) and bool(re.search(r"[a-z]", bare)) and not any(c.isdigit() for c in bare)
            and bare not in TITLE_STOPS and not _verb_like(bare))


# Words that end a title read after a rank: "principal firmware engineer and former ..." is "principal firmware engineer".
_TITLE_BREAKS = {"the", "a", "an", "and", "or", "to", "with", "on", "in", "at", "by", "from", "as", "that", "who",
                 "which", "is", "was", "of", "for"}
Span = tuple[str, tuple[str, ...], int, int, bool]


def _spans(words: _Words) -> list[Span]:
    """Every title-shaped phrase in a line, whoever's it is: each as written, as compared, where it starts and ends in
    words.text, and whether it names several people. In order, each place once."""
    text = words.text
    found: dict[tuple[int, int], Span] = {}

    def add(parts: list[str], start: int, end: int, head: int) -> None:
        phrase = re.sub(r"[^\w'’+]+$", "", " ".join(parts).lstrip("([{\"'“‘"))
        if not phrase:
            return
        key = _title_key(phrase.split())
        if key[-2:] in NOT_TITLES or key[:2] == ("doctor", "of"):
            return  # "the industry leader", and a degree: "a Doctor of Philosophy" (#421)
        found.setdefault((start, end), (phrase, key, start, end, _plural(parts[head])))

    covered: set[int] = set()
    for run in TITLE_RUN.finditer(text):
        parts = [(match.group(0), run.start() + match.start()) for match in _TOKEN.finditer(run.group(0))]
        lead = 0
        while lead < len(parts) and _leads_title(parts[lead][0]):
            lead += 1
        # A run ends at the word that owns the title after it, as "Lin's" or "Northbridge Robotics'" does, and before a
        # pronoun: "the VP of Engineering I replaced" (#397).
        owner = next((k for k in range(lead, len(parts)) if _possessive(parts[k][0])), len(parts) - 1)
        owner = next((k - 1 for k in range(lead, owner + 1) if _bare(parts[k][0]) in FIRST_PERSON), owner)
        parts = parts[lead:owner + 1]
        size = _title_end([word for word, _ in parts])
        if size < 2:
            continue
        title = parts[:size]
        end = title[-1][1] + len(title[-1][0])
        if _thing_follows(text[end:end + 40].split()[:2], (words.before(title[0][1]) or [""])[-1]) and not _bare(
                title[-1][0]).endswith("'s"):
            continue  # "the Battery Manager module"
        keys = [_title_word(word) for word, _ in title]
        written = [word for word, _ in title]  # once, not once a word: a run of thousands of capitals (#432)
        head = max(k for k in range(len(keys)) if _role_noun(keys, k, written))
        add(written, title[0][1], end, head)
        first = bisect.bisect_right(words.starts, title[0][1]) - 1  # the word it starts in: "(VP" (#376)
        covered.update(range(first, bisect.bisect_left(words.starts, end)))
    for ranked in RANKED.finditer(text):
        pieces = [(match.group(0), ranked.start() + match.start()) for match in _TOKEN.finditer(ranked.group(0))]
        # A title read after a rank ends at a word no title holds, or after punctuation: "lead rather than their
        # manager" is no title, and "lead, not their manager" ends at "lead" (#383).
        cut = next((k for k, (word, _) in enumerate(pieces)
                    if k and (_bare(word) in _TITLE_BREAKS | TITLE_STOPS or _ends_phrase(pieces[k - 1][0])
                              or word[:1] in OPENERS)), len(pieces))
        pieces = pieces[:cut]
        keys = [_title_word(word) for word, _ in pieces]
        # "Principal" heads a title only where no role noun follows it: "Senior Principal" at a firm, but "Senior
        # Principal Firmware Engineer" whole.
        # After a rank, a word shaped like a job heads a title in lowercase too: "senior clinical radiographer" (#403).
        nouns = [k for k in range(1, len(keys)) if _role_noun(keys, k, [word for word, _ in pieces]) or _agent_noun(keys[k])]
        noun = next((k for k in nouns if keys[k] != "principal" or k == nouns[-1]), None)
        if noun is None:
            continue
        while noun + 1 in nouns and not _possessive(pieces[noun][0]) and not _ends_phrase(pieces[noun][0]):
            noun += 1  # "senior nurse practitioner", "senior nurse manager": the role noun after one heads it (#403).
        before = words.before(ranked.start())
        if keys[0] == "lead" and before and _bare(before[-1]) in LEAD_AS_VERB:
            continue
        title = pieces[:noun + 1 + _level_after([word for word, _ in pieces], noun)]
        end = title[-1][1] + len(re.sub(r"[^\w'’+]+$", "", title[-1][0]))
        following = text[end:end + 40].split()
        if (following and not _ends_phrase(title[-1][0]) and _thing_follows(following[:2], (before or [""])[-1])
                and not _bare(title[-1][0]).endswith("'s")):
            continue
        add([word for word, _ in title], title[0][1], end, noun)
    for found_words, begin, finish, index in _word_titles(words, covered):
        add(found_words, begin, finish, index)
    return sorted(found.values(), key=lambda span: (span[2], span[3]))


def _level_after(words: list[str], head: int) -> int:
    """1 when a level such as "III" follows the role noun at `head`, else 0."""
    return int(head + 1 < len(words) and bool(LEVEL.fullmatch(words[head + 1])))


# In a draft, a title is a claim unless the line plainly gives it to someone else, in one of a few ways: it's the
# reader's ("your Staff Engineers"), someone the candidate reported or presented to ("reported to the VP of
# Engineering"), worked with, for or under, was mentored or hired by, or hired, mentored or managed themselves ("hired 4
# Test Engineers", "mentored Staff Engineer Lin"), someone named as doing something ("The VP of Engineering approved the
# plan", "Later, the VP of Engineering asked me to lead ..."), or a letter's greeting. Anything else, or anything this
# can't place, is a claim and has to be a title the candidate held (#318, #368). "Succeeded the VP", "stepped in for
# the VP", "took over from the VP" and "also the VP" are claims.
# Verbs that give the title after them, with "the", "a", a count or a name, to someone else: "hired the VP of
# Engineering", "mentored 4 Senior Engineers", "briefed the CTO".
ATTRIBUTIONS = {
    "hired", "hire", "hires", "hiring", "recruited", "recruit", "recruits", "recruiting", "onboarded", "onboard",
    "managed", "manage", "manages", "managing", "supervised", "supervise", "supervises", "supervising", "mentored",
    "mentor", "mentors", "mentoring", "coached", "coach", "coaches", "coaching", "trained", "train", "trains",
    "interviewed", "interview", "interviews", "interviewing", "advised", "advise", "advises", "advising", "briefed",
    "brief", "briefs", "briefing", "pitched", "supported", "support", "supports", "supporting", "helped", "help",
    "helps", "helping", "assisted", "assist", "assists", "assisting", "thanked", "met", "meet", "meets", "convinced",
    "persuaded", "told", "asked", "emailed", "called", "informed", "updated", "impressed", "introduced",
    "recommended", "nominated", "sponsored", "shadowed", "guided", "taught", "showed", "invited", "hosted",
    "accompanied", "welcomed", "lobbied", "reminded", "warned", "led", "grew", "developed",
    # Verbs that give someone something: "gave the plant manager a weekly summary" (#376).
    "gave", "give", "gives", "giving", "sent", "send", "sends", "sending", "handed", "hands", "consulted", "contacted",
    "notified", "alerted",
}
# Words before "for" that make what follows the candidate's to stand in: "stepped in for the VP", "covered for the VP".
STAND_IN = {"in", "covered", "cover", "covering", "covers", "deputised", "deputized", "deputising", "deputizing",
            "acted", "acting", "act", "subbed", "substituted", "substitute", "substituting", "proxy", "backup",
            "replacement", "successor", "interim", "understudy", "surrogate", "stand", "standin", "up"}
# Words before "from" that make the title after it the candidate's: "took over from the VP", "promoted from Staff".
TAKE_OVER = {"over", "took", "assumed", "succeeded", "replaced", "relieved"}
# Words before "for" and a role that say it wasn't the candidate's to hold yet: "interviewed candidates for the VP
# role", "I am applying for the Staff Engineer role".
RECRUITING = {"applying", "applied", "apply", "application", "considered", "interviewed", "interviewing", "interview",
              "interviews", "screened", "screening", "sourced", "sourcing",
              "hired", "hiring", "recruited", "recruiting", "candidates", "candidate", "applicants", "shortlist",
              "shortlisted", "panel", "search", "searched", "posted", "posting", "backfill", "backfilled", "opened",
              "headcount", "requisition", "description", "rubric", "interviewers"}
# Verbs a title can't be the subject of in the sense of doing something, since they say what it is: "The VP of
# Engineering was me".
COPULAS = {"was", "is", "are", "were", "am", "be", "been", "being", "became", "become", "becomes", "remained",
           "remains", "stayed", "has", "had", "have", "seemed", "looked", "felt", "sounded"}
# Verbs said of someone else after their title, beyond those ending in -ed: "The VP of Engineering made me ...".
OTHER_VERBS = {"said", "says", "gave", "gives", "wrote", "writes", "told", "tells", "made", "makes", "took", "takes",
               "saw", "sees", "sent", "sends", "signed", "signs", "asked", "asks", "thought", "thinks", "led", "leads",
               "ran", "runs", "hired", "hires", "approves", "chose", "chooses", "picked", "put", "puts", "let", "lets",
               "set", "sets", "met", "meets", "kept", "keeps", "left", "brought", "brings", "taught", "teaches",
               "found", "finds", "won", "wins", "drove", "drives", "bought", "buys", "built", "builds", "heard",
               "hears", "got", "gets", "came", "comes", "went", "goes", "owns", "wants", "needs", "sponsors", "funds",
               "reviews", "approved", "agreed", "praised", "spoke", "speaks", "stood", "sat", "paid", "pays", "knew",
               "knows", "liked", "likes", "loved", "loves", "trusted", "trusts", "invited", "invites", "pulled",
               "pushed", "called", "calls", "named", "assigned", "assigns", "offered", "offers", "promoted",
               "promotes", "moved", "moves", "handed", "hands", "showed", "shows", "joined", "joins", "used", "uses"}
# -ed words after a title that leave it the candidate's: "The VP of Engineering named in 2020".
SELF_VERBS = {"being", "becoming", "remaining", "staying", "serving", "acting", "working", "named", "appointed",
              "elected", "titled", "designated", "remained", "stayed", "credited", "listed", "known", "promoted",
              "hired", "recruited", "selected", "chosen", "tapped", "picked", "considered", "nominated", "offered",
              "slated", "confirmed"}
IRREGULAR_VERBS = {"built", "wrote", "led", "ran", "met", "told", "gave", "sent", "took", "brought", "taught", "found",
                   "kept", "left", "saw", "heard", "won", "chose", "drove", "hire", "hires", "support", "supports",
                   "replace", "replaces", "advise", "advises", "help", "helps", "coach", "coaches", "mentor", "mentors"}


def _counts(word: str) -> bool:
    """Whether a bare word is a count of people or things, not a year: "2", "two", "one"."""
    return (word.isdigit() and not re.fullmatch(_YEAR, word)) or word in NUMBER_WORDS or word == "one"


# Words that, with the candidate named in the same sentence, say a title was theirs too: "and I did too" (#397).
SELF_TOO = {"too", "likewise", "also", "both", "well", "included", "including", "either"}


# Words that, right after "the" or "a", describe the title after them rather than saying whose it is: "the then VP".
ADJECTIVAL = {"then", "now", "first", "former", "current", "eventual", "future", "new", "old", "previous", "longtime",
              "outgoing", "incoming", "interim", "founding", "sole", "only", "same", "other", "late"}
# Verbs before "the" that say the title was the candidate's: "is", "became", "named", ... ("me" claims it too).
CLAIM_VERBS = CLAIM_CUES - {"still", "again", "also", "then", "later", "now", "formerly", "previously", "eventually",
                            "finally", "first", "once", "currently", "since", "soon"}


def _inside(word: str) -> bool:
    """Whether a bare word before a title can be a word of its phrase, after the word that opens the phrase: "billing" in
    "the billing operations manager", "then" in "the then VP of Engineering"."""
    if word in ADJECTIVAL:
        return True
    return (bool(word) and bool(re.search(r"[a-z]", word)) and word not in TITLE_STOPS and word not in CLAIM_VERBS
            and word not in RELATIVES | PRONOUNS | FIRST_PERSON | NOT_HELD | DETERMINERS and not _counts(word)
            and not word.endswith(("'s", "s'", "n't")))


# Words before a title that put the candidate among the people it names: "the other VPs", "my peer directors" (#376).
PEERS = {"other", "fellow", "peer", "peers", "brother", "sister"}
# What's someone's own when it's theirs, so "the VP's shoes" and "the VP's place" are the role: "filled the VP's shoes".
TAKEN_PLACES = {"shoes", "place", "stead", "footsteps", "workload", "spot", "seat"}
# What a role noun in lowercase owns that makes it a title, as the role itself: "took over the director's duties".
TAKEN_ROLES = TAKEN_PLACES | {"duties", "responsibilities", "role", "job", "title", "position", "remit", "mandate",
                              "portfolio", "mantle", "hat", "post"}
# Words that take over what's someone else's: "took over the VP's team", "inherited the VP's reports".
TAKES = TAKE_OVER | STAND_IN | {"inherited", "inherit", "inheriting", "filled", "fill", "filling", "stepped", "covered",
                                "acted", "assumed", "took", "taking", "replacing", "succeeding"}
# Last words of an organization's name, which is no person: "Globex Automation, VP of Engineering, led ...".
ORGANIZATION_WORDS = {"inc", "llc", "ltd", "llp", "plc", "gmbh", "ag", "corp", "corporation", "company", "co", "group",
                      "partners", "holdings", "industries", "solutions", "systems", "technologies", "technology",
                      "labs", "laboratories", "robotics", "automation", "instruments", "software", "networks", "bank",
                      "university", "college", "institute", "foundation", "health", "hospital", "capital", "ventures",
                      "media", "studios", "games", "energy", "motors", "analytics", "dynamics", "logistics",
                      "electronics", "semiconductor", "semiconductors", "aerospace", "pharma", "pharmaceuticals",
                      "biotech", "therapeutics", "consulting", "services", "works", "enterprises", "agency",
                      "associates", "international", "global", "worldwide", "team", "department", "board"}


def _taken_over(after: str) -> bool:
    """Whether what follows a title says its holder left it and the candidate took it over: "left, I took the role",
    "retired in 2021, and I replaced her" (#418), ", Ana Price, left, I took the role" (#454)."""
    named = SET_OFF_NAME.match(after)
    after = after[named.end():] if named else after
    words = [_bare(word) for word in after.split()[:3]]
    while words and (words[0] in PLURAL_ADVERBS or _adverb(words[0])):
        words.pop(0)
    return bool(words) and words[0] in LEFT_VERBS and (_took_over(after, _left(words)) or bool(TOOK_TEAM.search(
        re.split(r"[.!?]", after, maxsplit=1)[0])))


# A name set off by commas right after a title: "the ward manager, Ana Price, left" (#454).
SET_OFF_NAME = re.compile(r"\s*,(?:\s+[A-Z][\w'’.-]*){1,3},")
# What the holder of a title was, beyond "was", when they left it for good: "was fired", "was let go" (#454).
REMOVED = {"fired", "dismissed", "sacked", "let", "laid", "replaced", "moved", "transferred", "reassigned", "promoted",
           "removed", "ousted", "made"}


def _left(words: list[str]) -> bool:
    """Whether the words after a title say its holder left it for good: "left", "retired", "was let go", not "was
    impressed" (#454)."""
    return bool(words) and (words[0] in LEFT_VERBS - {"was"} or (words[0] == "was" and words[1:2] != [] and words[1] in REMOVED))


# Taking over what someone who left ran: "When the VP of Engineering left, I took over her team" (#418). Reports are her
# people only right after "her" or "the", not "the weekly reports" (#454).
TOOK_TEAM = re.compile(r"\b(?:I|we)\s+(?:\w+\s+)?(?:took\s+over|took\s+on|inherited|took\s+charge\s+of)\s+(?:her|his|their|"
                       r"the)\s+(?:(?:\w+\s+)?(?:team|teams|group|department|org|organi[sz]ation|staff|function|unit|"
                       r"ward)|(?:direct\s+)?reports)\b", re.I)


# Verbs for leaving a role: "When the Director of Data Platform left", "the VP retired" (#418).
LEFT_VERBS = {"left", "departed", "retired", "resigned", "quit", "stepped", "moved", "went", "exited", "transferred", "was"}


def _took_over(rest: str, left: bool = False) -> bool:
    """Whether the rest of a sentence, after a title set off as someone else's, says the candidate took it over: "left, I
    took the role", "I replaced her", "I succeeded her", "I took over", "I stepped into the role", "I filled her role", "I
    was named her successor", "I was given the role", "I won the job", "the role became mine", "the board gave me the
    job", not "I led 3 robot launches", "I took over the hiring plan" or "I was promoted to Principal Firmware Engineer"
    (#424, #454). `left` says its holder left it for good, and then "I was promoted", "I was promoted into it", "I held it
    until 2023", "I was it", "I became the new one" and "the board picked me" take it over too. A semicolon doesn't end
    what's read: "left; I was her successor" (adv-next)."""
    sentence = re.split(r"[.!?]", rest, maxsplit=1)[0]
    if ROLE_TO_ME.search(sentence) or re.search(r"\bI(?:'m|\s+am|\s+was|\s+became|\s+had\s+become)\s+(?:\w+\s+)?(?:her|his|"
                                                r"their|the|its)\s+(?:successor|replacement)\b", sentence, re.I):
        return True  # "the role fell to me", "the role became mine", "the board gave me the job", "I was her successor"
    if left and (re.search(r"\bI\s+(?:was|became|had\s+become)\s+(?:it|the\s+new\s+one)\s*$", sentence, re.I)
                 or PICKED_ME.search(sentence)):
        return True  # "When Dana Lee, the VP of Engineering, left, I was it", "..., the board picked me"
    tokens = sentence.split()
    words = [_bare(token) for token in tokens]
    for k, word in enumerate(words):
        if word not in FIRST_PERSON:
            continue
        m = k + 1
        while m < len(words) and m - k <= 3 and (words[m] in TOOK_FILLERS or _adverb(words[m])):
            m += 1
        if m >= len(words):
            continue
        verb, tail = words[m], []
        for token in tokens[m + 1:m + 7]:
            tail.append(_bare(token))
            if _ends_phrase(token):
                break
        # What the candidate was named, not whom they named: "I was named her successor", not "I hired her replacement".
        given = verb in NAMED_TO and "was" in words[k + 1:m]
        # A thing replaced with another isn't the person: "I replaced the paper rota with a dashboard", though "I replaced
        # her with no handover" and "I replaced the matron with ease" are (#454).
        swapped = verb == "replaced" and "with" in tail and not any(
            word in FIRST_PERSON | {"her", "him", "them", "she", "he", "they"} or _title_word(word) in ROLE_NOUNS
            or token[:1].isupper() for word, token in zip(tail[:tail.index("with")], tokens[m + 1:], strict=False))
        if verb in ("succeeded", "replaced", "relieved") and not swapped or (given and any(
                word in ("successor", "replacement", "succeed", "replace") for word in tail[:4])):
            return True
        if verb in ROLE_TAKERS or given or verb in ROLE_WINS:
            j = 0
            while j < len(tail) and tail[j] in TOOK_PARTICLES | TAKE_VERBS | NAMED_TO:
                j += 1
            if j == len(tail) and verb in ROLE_TAKERS and (j or _ends_phrase(tokens[m]) or m + 1 == len(tokens)):
                return True  # "I took over.", "I stepped in for her.", "I took it on."
            # Once its holder left: "I was promoted.", "I was promoted into it", "I held it until 2023" (#454).
            if left and (verb in ROLE_TAKERS or given) and all(word in HELD_WHEN or _dated(word) for word in tail[j:]) and (
                    j or given or _ends_phrase(tokens[m]) or m + 1 == len(tokens)):
                return True
            if j < len(tail) and tail[j] in TAKEN_ROLES | ROLE_WORDS | {"vacancy", "gap"} and tail[j + 1:j + 2] not in (
                    ["of"], ["as"]):
                return True  # "took the role", "filled her role", "took her place", "was asked to take the role"
    return False


# The role given to the candidate, said of the role or of whoever gave it: "the role fell to me", "the title became
# mine", "the role was given to me", "the board gave me the job", "they handed me her title", "gave the role to me" (#454).
_ROLE_NOUN = r"(?:role|job|post|position|title|seat)"
ROLE_TO_ME = re.compile(
    rf"\b(?:the|her|his|their|that)\s+{_ROLE_NOUN}\s+(?:(?:fell|went|passed|was\s+(?:given|handed|offered|awarded|passed)"
    rf"|got\s+(?:given|handed|passed))\s+(?:on\s+)?to\s+me|(?:became|was|is)\s+(?:all\s+)?mine)\b"
    rf"|\b(?:gave|give|handed|hand|offered|awarded|granted|passed)\s+me\s+(?:the|her|his|their|that)\s+{_ROLE_NOUN}\b"
    rf"(?!\s+(?:of|as)\b)|\b(?:gave|handed|offered|awarded|passed)\s+(?:the|her|his|their|that)\s+{_ROLE_NOUN}\s+(?:on\s+)?to\s+me\b",
    re.I)
# Whoever chose the candidate once a title's holder left, with nothing after it but whose place it was: "When the VP
# left, the board picked me", "..., they chose me to replace her", not "..., the board picked me to lead the review"
# (adv-next).
PICKED_ME = re.compile(r"\b(?:picked|chose|named|appointed|selected|tapped|promoted|elected)\s+me\b(?=\s*(?:$|[,;:)\]—–]|"
                       r"\s+(?:as\s+(?:her|his|their)\s+(?:successor|replacement)|to\s+(?:replace|succeed)\s+(?:her|him|"
                       r"them)|in\s+(?:her|his|their)\s+(?:place|stead)|instead)\b))", re.I)
# Words for how long a role was held, after it: "held it until 2023", "promoted in 2021" (#454).
HELD_WHEN = {"until", "till", "through", "in", "since", "from", "for", "to", "years", "year", "months", "month", "later",
             "soon", "after", "that", "then", "spring", "summer", "autumn", "fall", "winter", "early", "late", "mid"}


# Words between the candidate and a verb that takes a role over: "I then took the role", "I was promoted into it".
TOOK_FILLERS = {"then", "soon", "quickly", "eventually", "later", "also", "formally", "officially", "promptly", "just",
                "had", "have", "was"}
# Verbs that take a role, and verbs for being given one: "took the role", "stepped into her shoes", "was named to the role".
ROLE_TAKERS = {"took", "assumed", "inherited", "filled", "stepped", "moved", "slotted", "got", "covered", "held", "acted"}
# The same verbs as said after "to": "was asked to take the role".
TAKE_VERBS = {"take", "fill", "step", "assume", "inherit", "cover", "hold"}
NAMED_TO = {"named", "appointed", "promoted", "made", "chosen", "picked", "tapped", "asked", "hired", "brought", "elected",
            "selected", "given", "handed", "offered", "awarded", "granted"}
# Verbs that take a role only when they name it: "won the role", "landed the job", not "won it" (#454).
ROLE_WINS = {"won", "landed", "secured", "earned"}
# Words between such a verb and the role: "took over the role", "stepped into her shoes".
TOOK_PARTICLES = {"over", "into", "in", "up", "on", "to", "for", "from", "it", "the", "her", "his", "their", "that", "this",
                  "its"}


# Words that deny holding the title after them: "not a people manager", "never the VP of Engineering", "wasn't the Head
# of Firmware", "without being its manager", "neither the VP nor the CTO", "rather than their manager" (#376).
NOT_HELD = {"not", "never", "neither", "without"}
# Words that may stand between such a word and the title it denies: "was never the", "have not been a", "never served
# as the", "never held the ... title". "Only", "just", "merely", "really", "longer" and the like affirm it instead.
DENIED_THROUGH = {"be", "been", "being", "was", "were", "is", "am", "are", "have", "has", "had", "ever", "even", "yet",
                  "once", "as", "a", "an", "the", "their", "his", "her", "its", "your", "our", "my", "served", "serve",
                  "serving", "worked", "work", "working", "held", "hold", "holding", "become", "became", "becoming",
                  "named", "titled", "made", "got", "promoted", "to", "officially", "formally"}
# Words after a denied title, in its clause, that say it was held after all, at another time: "not a manager until
# 2020", "not the VP since 2022", "never a manager again", "not a manager for long", "not the VP at the time".
HELD_AFTER_ALL = {"until", "till", "before", "since", "after", "anymore", "longer", "again", "prior", "later", "first",
                  "initially", "originally", "briefly", "long", "while", "then", "now", "when", "once", "year", "years",
                  "month", "months", "week", "weeks", "day", "days", "decade", "decades", "time", "times", "except",
                  "save"}


# Words opening a title read in lowercase that, denied, say it was held: "not a bad people manager", "not your typical
# engineering manager", "never the only test lead" (#376).
HELD_ANYWAY = ADJECTIVAL | DESCRIPTORS | {
    "typical", "bad", "average", "ordinary", "usual", "normal", "regular", "traditional", "conventional", "classic",
    "standard", "worst", "perfect", "ideal", "model", "mere", "simple", "terrible", "poor", "lousy", "weak", "mediocre",
    "boring", "stereotypical", "textbook", "archetypal", "last", "token", "everyday", "generic",
    # Words that disparage or describe how someone did a job, which a denial of them says was held: "not an absentee
    # director", "never a remote director of firmware", "not an ivory-tower director" (#399).
    "absentee", "absent", "distant", "remote", "ivory", "aloof", "detached", "micromanaging", "overbearing",
    "domineering", "controlling", "strict", "harsh", "lenient", "toxic", "negligent", "incompetent", "ineffective",
    "inexperienced", "unqualified", "reluctant", "accidental", "armchair", "figurehead", "titular", "nominal", "lazy",
    "arrogant", "cold", "rigid", "soft", "tough", "demanding", "mean", "abusive", "dismissive", "passive",
    "aggressive", "combative", "indifferent", "careless", "clueless", "heartless", "ruthless", "pushy", "bossy",
    "grumpy", "moody", "petty", "vain", "autocratic", "authoritarian", "dictatorial", "tyrannical", "bureaucratic",
    "unpopular", "unpleasant", "unfair", "unkind", "unhelpful", "unapproachable", "unavailable", "invisible",
    "disengaged", "disorganized", "disorganised", "chaotic", "nervous", "anxious", "insecure", "pompous", "obnoxious",
    "callous", "jealous", "selfish", "absentminded", "forgetful", "neglectful", "spineless", "hopeless", "useless",
    "powerless", "fake", "pretend", "faux", "pseudo", "quasi", "wannabe", "self", "difficult", "hostile", "brutal",
    "cruel", "sloppy", "lax", "slack", "timid", "shy", "indecisive", "erratic", "unreliable", "unresponsive",
    "inattentive", "uninvolved", "uncaring", "overworked", "overwhelmed", "burned", "burnt", "occasional", "reactive",
    "political", "stuffy", "starchy", "laissez", "dinosaur", "visible", "approachable", "fair", "kind", "caring",
    "involved", "engaged", "present", "available", "responsive", "humble", "patient", "honest", "transparent",
    "inclusive", "supportive"}


# After a denied title and "but", a place or time it was held at instead: "but at Globex Automation", "but here",
# "but I was later", "but in 2021" (#399).
HELD_ELSEWHERE = re.compile(
    rf"\s*(?:,\s*)?(?:(?:I|[Ii]t)\s+(?:was|became|did)\s+)?(?:only\s+|just\s+)?(?:at\s+(?:[A-Z]|another|a\s+different|the\s+next)|"
    rf"in\s+(?:[A-Z]|{_YEAR}|the\s+next|another|my\s+next|a\s+later)|by\s+{_YEAR}|from\s+{_YEAR}|after\s+|before\s+|"
    rf"since\b|until\b|here\b|there\b|later\b|then\b|now\b|afterwards?\b|elsewhere\b|eventually\b|soon\b|today\b)")


def _describes(word: str) -> bool:
    """Whether a bare word can name a field or kind of a title, as "firmware" does in "firmware and test engineers",
    rather than being a verb, a number or a word that only joins."""
    if not word or not re.search(r"[a-z]", word) or any(c.isdigit() for c in word):
        return False
    if word in TITLE_STOPS | NUMBER_WORDS | QUANTITIES or word in TITLE_LEADS or word in DESCRIPTORS:
        return False
    if word in RANKS or word in TITLE_PARTICIPLES:
        return True
    return not (len(word) > 4 and word.endswith(("ed", "ing"))) and word not in IRREGULAR_VERBS | FINITE_VERBS


def _adverb(word: str) -> bool:
    """Whether a bare word is an adverb in -ly, as "daily" and "often" aren't both, but not a verb such as "rely"."""
    return len(word) > 4 and word.endswith("ly") and word not in LY_VERBS


# Verbs that end in -ly: "finance analysts rely on it".
LY_VERBS = {"apply", "reply", "imply", "tally", "rally", "bully", "supply", "comply", "multiply", "sully", "dally",
            "ally", "fly", "rely"}


# Words of the candidate's own, as subject or object: "and I", "like me", "were 2 of us".
SELF_WORDS = {"i", "me", "myself", "we", "us", "ourselves", "i've", "i'd", "i'm", "we've", "we're"}
# Words that may stand between a plural title and the verb it's the subject of: "Finance analysts also use ...".
PLURAL_ADVERBS = {"also", "often", "still", "now", "then", "all", "both", "each", "always", "usually", "rarely",
                  "sometimes", "never", "really", "even", "already", "later", "soon", "together", "here", "there",
                  "too", "regularly", "not"}


# In the sources, a title is the candidate's only where a line plainly says they held it, in one of a few ways: a role
# heading, the master resume's headline or a fact bank's role line; a line or clause the title opens and that goes on
# only with where, when or what, as a fact bank writes ("Software lead on 3 robot launches", "Acting Firmware Director
# (interim, 9 months)"); or "I", or no one, before "was", "became", "served as", "joined ... as", "promoted to",
# "stepped up to", "held the title of" or "held the ... role", or "My title was" (#283, #323, #366). Never where the
# clause denies or hedges it ("Never VP of Engineering", "Aspiring VP of Engineering", "I was not ..."), or gives it to
# anyone else ("Lin became ...", "Staff Engineer on my team built the simulator", "I was Staff Engineer Lin's mentor").
# Anything else approves nothing (#351).
# Words that name someone other than the candidate as the subject of what follows them.
# "His", "her" and "their" aren't here: "Staff Engineer on their controls team" says whose team, which _plain() reads.
PRONOUNS = {"they", "we", "he", "she", "it", "i", "you", "them", "us", "this", "that"}
# Words that open a phrase saying where or when, which may come before "I": "At Northbridge Robotics I became ...".
ADVERBIAL_OPENERS = {"in", "at", "for", "during", "after", "before", "since", "from", "until", "by", "on", "over",
                     "within", "through", "throughout", "following", "upon", "when", "once", "while", "across", "under"}
# "Held the Acting Firmware Director role": verbs that hold the role a title names (#366).
HOLDS_ROLE = HOLDS | {"filled", "kept", "accepted", "inherited", "occupied", "stepped", "moved", "grew", "took"}
# "Served as Staff Engineer", "joined Northbridge Robotics as Staff Engineer", "hired on as Staff Engineer": verbs
# before "as" whose subject holds the title after it. "Hired Lin as Staff Engineer" gives it to Lin, "interviewed as
# Staff Engineer" holds nothing, and "acted as Staff Engineer" says the work was done, not that the title was held.
AS_VERBS = {"served", "serve", "serves", "serving", "worked", "work", "works", "working", "started", "start", "starts",
            "began", "begin", "begins", "continued", "returned", "stayed", "remained",
            "came", "hired", "rehired", "brought", "joined", "rejoined", "retained", "kept", "named", "appointed",
            "elected", "confirmed", "took", "promoted", "reclassified"}
AS_PARTICLES = {"on", "in", "aboard", "back", "out", "up", "over", "again", "briefly", "first", "initially", "later",
                "then", "eventually", "officially", "formally"}
# Words that deny or hedge a title in the clause that names it: "Never VP of Engineering", "Aspiring VP of
# Engineering", "would-be Staff Engineer" (#351).
DENIALS = {"not", "never", "no", "nor", "neither", "none", "without", "hardly", "barely", "scarcely", "almost",
           "nearly", "non", "aspiring", "wannabe", "would", "could", "should", "might", "hopeful", "prospective",
           "potential", "future", "candidate", "nominal", "nominally", "honorary", "unofficial", "unofficially",
           "pseudo", "quasi", "mock", "shadow", "effectively", "essentially", "practically", "virtually", "basically",
           "informally", "facto", "wanted", "hoped", "aimed", "planned", "pending", "proposed", "offered"}
# Capitalized words a title may open with on a line of its own, beside those of the titles on record: a capital that
# opens a line may be any word's, so "Wannabe VP of Engineering" approves nothing.
QUALIFIERS = {"acting", "interim", "deputy", "assistant", "associate", "vice", "executive", "founding", "managing",
              "general", "technical", "head", "global", "regional", "area", "group", "corporate", "senior", "junior"}
# What may follow a title opening a fact bank's line, so the line is about the candidate: where, when or what.
PREPOSITIONS = {"on", "for", "at", "in", "across", "over", "during", "since", "from", "until", "till", "through",
                "throughout", "with", "within", "between", "via", "after", "before", "of", "under", "around", "amid",
                "among", "beyond", "while", "when", "inside", "alongside", "covering", "spanning"}
OWN_ING = {"leading", "running", "owning", "overseeing", "managing", "building", "driving", "directing", "heading",
           "covering", "spanning", "responsible", "accountable", "reporting"}
# Words for a team, which after "my" or "our" make the title someone's on it: "Staff Engineer on my team" (#351).
GROUP_NOUNS = {"team", "teams", "group", "groups", "org", "organization", "organisation", "department", "staff",
               "squad", "crew", "reports", "unit", "division", "lab", "office"}
# ", a role I held for 9 months" after a title opening a line says the candidate held it (#366).
ROLE_HELD = re.compile(r",\s+(?:a|the|one)\s+(?:role|title|position|post|job|rank)\s+(?:(?:that|which)\s+)?i\s+"
                       r"(?:held|had|filled|took|kept|carried|assumed|occupied)\b", re.I)


def _denies(word: str) -> bool:
    return word in DENIALS or word.endswith("n't")


def _denied_after(after: str, key: tuple[str, ...] | None = None) -> bool:
    """Whether what follows a title on its line denies something, so the line may deny the title: "Director of Firmware
    - never held", "I was Director of Firmware. Not really." A source line like that approves nothing (#351). Given the
    title, a negative that plainly denies something else doesn't count: another title, as in "Tech lead (not a people
    manager)" or "I was not their manager", or a thing after "no" or "without", as in "shipped with no downtime" or
    "with no break in service". One that says something of the title, as in "not officially", "never held" or "no
    title", or of anything else, as in "never missed a deadline", still does (#397)."""
    tokens = after.split()
    for i, token in enumerate(tokens):
        word = _bare(token)
        if (word in NEGATIONS or word.endswith("n't")) and (key is None or not _denies_other(tokens, i, key)):
            return True
    return False


# Words after a negative that say what it denies is the title itself, or holding it: "not officially", "never held",
# "no title", "not mine", "not really" (#397).
DENIES_TITLE = TITLE_NOUNS | HOLDS | ROLE_WORDS | {"named", "appointed", "elected", "made", "titled", "designated",
    "actual", "proper", "full", "genuine", "fully-fledged", "bona", "legitimate",
    "official", "officially", "formal", "formally", "really", "actually", "technically", "quite", "yet", "exactly",
    "strictly", "true", "truly", "real", "confirmed", "permanent", "permanently", "paid", "recognized", "recognised",
    "announced", "approved", "mine", "me", "myself", "i", "longer", "so", "in", "on", "by", "as", "legally",
    "contractually", "nominally", "publicly", "properly", "fully", "always", "ever", "once", "anymore", "again"}


def _denies_other(tokens: list[str], i: int, key: tuple[str, ...]) -> bool:
    """Whether the negative at i of the words after a title on a source's line plainly denies something other than the
    title: another title, or a thing after "no", "none" or "without" (#397)."""
    negative = _bare(tokens[i])
    if re.search(r"[,;:.!?)\]]$", tokens[i]):
        return False  # "VP of Engineering? No." denies whatever came before.
    found: list[str] = []
    for token in tokens[i + 1:i + 6]:
        word = _bare(token)
        if word in (DENIES_TITLE if not found else TITLE_NOUNS | ROLE_WORDS | HOLDS | {"mine", "me", "official",
                                                                                       "formal", "officially", "formally"}):
            return False
        if word in DETERMINERS and not found:
            continue
        found.append(word)
        if _role_noun([_title_word(word)], 0):
            # Another title, as "a people manager" or "their manager" is beside "Tech lead", not the title or one with
            # words left out of it, as "the VP" is of "VP of Engineering".
            return not _held(_title_key(found), {key})
        if re.search(r"[,;:.!?)\]]$", token):
            break
    return bool(found) and negative in ("no", "none", "without")


# Words that deny outright, wherever they stand on a source's line after its title.
NEGATIONS = {"not", "never", "no", "nor", "neither", "none", "nobody"}


def _dated(word: str) -> bool:
    """Whether a bare word gives a date or a count: "2022", "March", "9", "present"."""
    return bool(re.search(r"\d", word)) or _date_word(word) or word in ("present", "now", "current", "today")


def _owned(before: list[str], after: str = "", phrase: str = "", vocab: set[str] | frozenset[str] = frozenset(),
           employers: frozenset[str] = frozenset()) -> bool:
    """Whether a line of the sources claims a title for the candidate, given the words before it on its line, what
    follows it there, the title as written, the words the titles on record are made of and those of the employers on
    record (#283, #351, #366, #380)."""
    if _labelled_others(before) or after.startswith(("'", "’")):
        return False  # "Mentor: Distinguished Engineer Lin", "the Acting Director's deputy".
    tokens = _clause_tokens(before)
    key = _title_key(phrase.split()) if phrase else None
    if (tokens is None or _denied_after(after, key) or not _opens_own(before, employers) or _goal(before, after)
            or _hedged(after) or _note_hedges(after, employers)):
        return False
    if _runs_into_name(phrase, vocab) or _bracket_names(after, vocab, employers):
        return False  # "VP of Engineering Dana Lee", "Acting Firmware Director (Dana Lee, 9 months)" (#380).
    words = [_bare(word) for word in tokens]
    if any(_denies(word) for word in words) or any(_denies(_bare(word)) for word in phrase.split()):
        return False
    if not words and not after.strip(" .,;:!?") and not any(_bare(word) for word in before):
        return False  # A title alone on its line, as approved-terms.txt lists terms, says nothing of who held it (#380).
    while words and words[-1] in OWN_LEADS:
        words.pop()
    if not words:
        # A first word no title on record has, as "Tech" in "Tech lead on the freight billing pipeline rebuild", is kept as
        # part of the title, so "Aspiring VP of Engineering" approves no "VP of Engineering" (_unknown_lead, #397).
        return _own_line(after)
    if not _owned_next(after):
        return False
    if words[-1] in NAMING_VERBS and _title_word(phrase.split()[0] if phrase else "") not in vocab:
        return False  # "Appointed Dana Lee Acting Firmware Director", "Made Dana VP of Engineering" (#380).
    # "Became the team's Acting Director", "became their VP": whose team it is doesn't change who became it.
    if len(words) > 1 and (words[-1] in OTHERS | {"our", "my"} or words[-1].endswith(("'s", "s'"))):
        while len(words) > 1 and (words[-1] in OTHERS | {"our", "my"} or words[-1].endswith(("'s", "s'"))):
            words.pop()
        if words[-1] == "the":
            words.pop()
        if not words or not (words[-1] in OWN_CUES or words[-1] == "as"):
            return False
        if words[-1] in NAMING_VERBS:
            return False  # "Made her VP of Engineering", "Named their VP": who was named is someone else (#380).
    role = _bare(after.split()[0]) in ROLE_WORDS if after.split() else False
    if words[-1] in ("a", "an", "the"):
        words.pop()
        if not words:
            return False  # "The Staff Engineer reviewed it": someone else, or a thing.
        if role:
            # "Held the Acting Firmware Director role", "took on the VP title", "stepped into the VP role" (#366).
            while len(words) > 1 and words[-1] in AS_PARTICLES | {"into", "to"}:
                words.pop()
            if words[-1] not in HOLDS_ROLE:
                return False
            words.pop()
            return _self_subject(words, tokens[:len(words)])
    if words[-1] == "as":
        if len(words) == 1:
            return _as_self(after)  # "As Staff Engineer, I led ...", not "As VP of Engineering, Dana Lee ..."
        if words[-2] in ("well", "such", "same", "so"):
            return False
        rest = words[:-1]
        while len(rest) > 1 and rest[-1] in AS_PARTICLES:
            rest.pop()
        if rest[-1] in AS_VERBS:
            rest.pop()
            return _self_subject(rest, tokens[:len(rest)])
        # "Joined Northbridge Robotics as Staff Engineer": the employer between "joined" and "as".
        joined = next((k for k in range(len(rest) - 1, max(len(rest) - 8, 0) - 1, -1) if rest[k] in ("joined", "rejoined")),
                      None)
        if joined is None or any(word in RELATIVES | PRONOUNS | FIRST_PERSON for word in rest[joined + 1:]):
            return False
        return _self_subject(rest[:joined], tokens[:joined])
    if words[-1] in OWN_CUES:
        rest = words[:-1]
    elif words[-1] in ("to", "into"):
        rest = words[:-1]
        while rest and rest[-1] in MOVE_PARTICLES:
            rest.pop()
        if not rest or rest[-1] not in MOVES:
            return False  # "2 promoted to", "reported to": no move of the candidate's.
        rest.pop()
    elif words[-1] == "of" and len(words) > 3 and words[-2] in TITLE_NOUNS and words[-3] == "the":
        # "Held the title of", "took on the role of", "stepped into the role of".
        rest = words[:-3]
        if len(rest) > 1 and rest[-1] in MOVE_PARTICLES | {"into", "to"} and rest[-2] in HOLDS | MOVES:
            rest.pop()
        if not rest or rest[-1] not in HOLDS | MOVES:
            return False
        rest.pop()
    else:
        return False
    return _self_subject(rest, tokens[:len(rest)])


# Verbs that name someone to a title, with that someone between: "Made her VP of Engineering", "Appointed Dana Lee
# Acting Firmware Director". With nothing between, the candidate was named: "Appointed Acting Firmware Director" (#380).
NAMING_VERBS = {"named", "appointed", "elected", "made", "titled", "designated"}
# Words that name a goal rather than a title held, in a label before a title or right after it: "Objective: VP of
# Engineering", "Next role: Director of Firmware", "Goal: become ...", "Director of Firmware (target)" (#380).
GOALS = {"objective", "objectives", "goal", "goals", "target", "targets", "targeted", "targeting", "next", "desired",
         "seeking", "sought", "aim", "aims", "aiming", "aspiration", "aspirations", "aspire", "aspiring", "ideal", "dream",
         "ambition", "ambitions", "want", "wants", "wanted", "wish", "hope", "hoping", "plan", "plans", "planned",
         "pursuing", "pursue", "interested", "interest", "interests", "looking", "preferred", "prefer", "intended",
         "applying", "apply", "application", "future", "someday", "eventual", "wishlist", "sought-after"}
# Words for a person in a label before a title: "Sponsor - VP of Engineering Dana Lee", "References: ..." (#380).
PEOPLE_NOUNS_LABELS = PEOPLE_LABELS - {"reported", "report", "under", "by", "with", "to", "skip"} | {"references",
                                                                                                    "referees"}
# Words of a label before a title that say it was held: "Title: Acting Firmware Director", "Previous role - Firmware
# Engineering Manager", "Promoted (2020): Firmware Engineering Manager" (#380).
HELD_LABELS = {"title", "titles", "role", "roles", "position", "positions", "job", "jobs", "current", "currently",
               "previous", "previously", "last", "latest", "former", "formerly", "past", "prior", "recent", "recently",
               "most", "held", "official", "officially", "my", "the", "and", "promoted", "promotion", "promotions",
               "rank", "level", "grade", "designation", "career", "history", "experience", "employment", "work",
               "occupation", "then", "later", "since", "from", "to", "until", "present"}


def _opens_own(before: list[str], employers: frozenset[str]) -> bool:
    """Whether what opens the clause holding a title in the sources leaves it the candidate's: the start of the line,
    dates, a label that says it was held ("Title:", "Previous role -"), an employer on record ("Northbridge Robotics:"),
    a sentence before it, or a clause that ends in no name before a semicolon, dash or bar. Not a name or anything else
    before a bracket or colon, as in "Dana Lee (VP of Engineering)", "Hired Lin (Staff Engineer)", "Dana Lee - VP of
    Engineering" or "Objective: VP of Engineering", and not a label for someone else or a goal (#380)."""
    floor = max(len(before) - CLAUSE_WORDS, 0)
    start = next((i for i in range(len(before) - 1, floor - 1, -1) if CLAUSE_END.search(before[i])), None)
    if start is None:
        return True
    prefix = [token for token in before[max(start - 12, 0):start + 1] if _bare(token)]
    if not prefix:
        return True
    words = [_bare(token) for token in prefix]
    mark = before[start][-1:]
    label = mark not in ".!?;" or len(words) <= 3
    if any(_title_word(word) in PEOPLE_NOUNS_LABELS or (label and word in GOALS) for word in words):
        return False
    if all(word in HELD_LABELS or _dated(word) or word in employers for word in words):
        return True
    if mark in ".!?":
        return True
    if mark in "(:":
        return False
    last = prefix[-1].rstrip(".;:!?(|·•–—-")
    return not last[:1].isupper() or words[-1] in employers or _dated(words[-1])


# Words right after a title on a source's line, or opening an aside after it, that hedge it: an offer, or a title held
# in name only, given to oneself or not yet (#413).
HEDGES = {"offer", "offers", "offered", "declined", "pending", "proposed", "unofficial", "unofficially", "informal",
          "informally", "titular", "nominal", "nominally", "facto", "equivalent", "ish", "almost", "nearly",
          "practically", "virtually", "basically", "essentially", "effectively", "rumored", "rumoured", "verbal",
          "verbally", "promised", "expected", "anticipated", "contingent", "conditional", "tentative", "tentatively",
          "notional", "pseudo", "quasi", "wannabe", "honorific", "unconfirmed", "unannounced", "unrecognized",
          "unrecognised", "aspirational", "nominated", "shortlisted", "finalist", "candidate"}
# Those that hedge a title wherever they stand on a role line in a fact bank's timeline, as "(offer declined)" does at
# its end, and not words that may say something else there, as "candidate" does in "PhD candidate" (#413).
ROLE_LINE_HEDGES = HEDGES - {"offers", "candidate", "nominated", "shortlisted", "finalist", "expected", "anticipated",
                             "almost", "nearly", "practically", "virtually", "basically", "essentially", "effectively"}
# Words that say a title was only sought or competed for, opening an aside after it or a part of a role line: "Ward
# Manager (interviewed, 2021)", "(runner-up)", "(applied)". After a word that ranks the try, so do the words for one:
# "(second interview, 2021)", "(final round)", "(second place)" (#431).
SOUGHT_ONLY = {"interview", "interviews", "interviewed", "interviewing", "runner", "runners", "shortlist", "applied",
               "applicant", "applying", "considered", "waitlisted", "unsuccessful", "rejected", "nominee", "contender",
               "nominated", "shortlisted", "finalist", "candidate"}
SOUGHT_RANKS = {"first", "second", "third", "final", "last", "1st", "2nd", "3rd", "panel", "phone", "onsite"}
SOUGHT_TRIES = {"interview", "interviews", "round", "rounds", "place", "choice", "pick"}
# Of HEDGES, those that open a part of a role line only as a hedge, not as how long it was: "(almost 3 years)".
ROLE_PART_HEDGES = HEDGES - {"almost", "nearly", "practically", "virtually", "basically", "essentially", "effectively"}
# Phrases after a title on a source's line that hedge it: "in all but name", "per my business card" (#413).
HEDGE_PHRASES = re.compile(
    r"\b(?:in\s+all\s+but\s+(?:name|title)|in\s+everything\s+but\s+(?:name|title)|in\s+name\s+only|on\s+paper|"
    r"business\s+card|so\s+to\s+speak|of\s+sorts|sort\s+of|kind\s+of|in\s+effect|in\s+practice|in\s+spirit|"
    r"per\s+(?:my|the|his|her|their|our|a|an)\b|according\s+to|self[\s-]+(?:titled|styled|appointed|proclaimed|described|"
    r"declared|named|given)|in\s+(?:my|the|our)\s+(?:own\s+)?(?:head|mind|eyes)|for\s+show|would[\s-]+be|in\s+waiting|"
    r"de\s+facto|in\s+progress|turned\s+down|interview\s+loop)\b", re.I)


# Words a note in brackets after a title may hold, with a date, and still approve it: what lowers it, and a place
# within the employer (#462).
LOWERING = {"deputy", "assistant", "associate", "acting", "interim", "intern", "trainee", "junior", "provisional",
            "unpaid", "part-time", "part", "time", "full-time", "full", "contract", "temporary", "temp", "secondment",
            "seconded", "cover", "locum", "fixed-term", "fixed", "term", "maternity"}
UNITS = {"ward", "team", "site", "unit", "lab", "plant", "clinic", "department", "division", "office", "floor", "group",
         "project", "programme", "program", "squad"}
DATED_NOTE = re.compile(r"\s*[(\[]([^)\]]*(?:\b(?:19|20)\d\d\b|\b\d+\s*(?:years?|months?|weeks?)\b|present)[^)\]]*)[)\]]",
                        re.I)


def _note_hedges(after: str, employers: frozenset[str]) -> bool:
    """Whether a note in brackets with a date, right after a title on a source's line, says anything of it but when,
    how long, what lowers it, the employer or a place within it, so the line approves nothing: "VP of Engineering (goal,
    2027)", "(withdrawn, 2021)", "(Dana Lee, 2019 – 2021)", not "(acting, 2021)", "(interim, 9 months)", "(Northbridge
    Robotics, 2022)" or "(surgical ward, 2021 – 2022)" (#462)."""
    note = DATED_NOTE.match(after)
    if note is None:
        return False
    for part in note.group(1).split(","):
        words = [_bare(word) for word in re.sub(rf"(?:{_MONTH})\.?|\b(?:19|20)\d\d\b|[–—-]|\bto\b|\bpresent\b|"
                                                 r"\b\d+\s*(?:years?|months?|weeks?)\b|\b(?:almost|about|nearly|over)\b",
                                                 " ", part, flags=re.I).split()]
        words = [word for word in words if word]
        if words and not (all(word in LOWERING for word in words) or all(word in employers for word in words)
                          or words[-1] in UNITS):
            return True
    return False


def _hedged(after: str) -> bool:
    """Whether what follows a title on a source's line hedges it, so the line approves nothing: "VP of Engineering
    (offer)", "VP of Engineering in all but name", "VP of Engineering (self-titled)", "VP of Engineering, per my business
    card", not "Staff Engineer on the offers team" (#413)."""
    clause = re.split(r"[.;!?|]", after, maxsplit=1)[0]
    if HEDGE_PHRASES.search(clause):
        return True
    first = [_bare(word) for word in re.sub(r"^\s*(?:[(\[,:]|[-–—])?\s*", "", clause).split()[:2]]
    return any(word in HEDGES for word in first) or _sought(first)


def _sought(words: list[str]) -> bool:
    """Whether the first words of an aside after a title, bare, say it was only sought: "interviewed", "runner up",
    "second interview", "final round" (#431)."""
    return bool(words) and (words[0] in SOUGHT_ONLY or (len(words) > 1 and words[0] in SOUGHT_RANKS
                                                        and words[1] in SOUGHT_TRIES))


def _hedged_part(part: str) -> bool:
    """Whether a part of a source's role line, other than its title, hedges the title or gives it to someone else:
    "interviewed", "second interview", "runner-up", "finalist", "my manager", not "Larkmoor Hospitals Trust", "surgical
    ward" or "almost 3 years". Such a line approves nothing, with a year as without one (#431)."""
    words = [_bare(word) for word in _title_line(part).split()][:2]
    return bool(words) and (words[0] in ROLE_PART_HEDGES or _sought(words) or _names_holder(part))


def _role_line_titles(parts: list[str]) -> Iterator[tuple[str, ...]]:
    """The titles of a source's role line, each with a word of its own that lowers it, as a line of its own reads one
    after a title: "Ward Manager (acting, 2021)" is "Acting Ward Manager" (#381, #431)."""
    titled = [k for k, part in enumerate(parts) if _title_field(part)]
    lowered = next((words[0] for k, part in enumerate(parts) if k not in titled
                    and len(words := [_title_word(word) for word in _title_line(part).split()]) == 1
                    and words[0] in KEPT_QUALIFIERS), None)
    for k in titled:
        key = _title_key(_title_line(parts[k]).split())
        yield key if lowered is None or any(word in KEPT_QUALIFIERS for word in key) else (lowered, *key)


def _goal(before: list[str], after: str) -> bool:
    """Whether the sources name a title as a goal: in the clause before it, or in a label opening that clause, as
    "Objective: VP of Engineering", "Goal: become Director of Firmware" or "Next role - Director of Firmware", or in
    the first words after it, as "Director of Firmware (target)" (#380)."""
    floor = max(len(before) - CLAUSE_WORDS, 0)
    ends = [i for i in range(len(before) - 1, floor - 1, -1) if CLAUSE_END.search(before[i])][:2]
    clause = before[ends[0] + 1:] if ends else before[floor:]
    label = before[(ends[1] + 1 if len(ends) > 1 else floor):ends[0] + 1] if ends else []
    if len([word for word in label if _bare(word)]) > 3:
        label = []  # A clause before, not a label: "Hit every launch target; promoted to ...".
    following = re.split(r"[.;!?|]", after, maxsplit=1)[0].split()[:4]
    return any(_bare(word) in GOALS for word in [*label, *clause, *following])


def _runs_into_name(phrase: str, vocab: set[str] | frozenset[str]) -> bool:
    """Whether a title read on through "of", or after VP, runs into a name: "VP of Engineering Dana Lee", not
    "Director of Firmware" or "Director of Firmware Engineering" (#380)."""
    keys = [_title_word(word) for word in phrase.split()]
    if "of" in keys:
        field = keys[keys.index("of") + 1:]
    elif keys and keys[0] in VP_HEADS:
        field = keys[1:]
    else:
        return False
    return len(field) > 1 and field[-1] not in vocab


def _bracket_names(after: str, vocab: set[str] | frozenset[str], employers: frozenset[str]) -> bool:
    """Whether a bracket right after a title names someone: "(Dana Lee, 9 months)", not "(interim, 9 months)" or
    "(Northbridge Robotics, 2022)", or a name alone does after a dash, bar or colon: "VP of Engineering - Dana Lee"
    (#380)."""
    def named(token: str) -> bool:
        return (token[:1].isupper() and not _dated(_bare(token)) and _title_word(token) not in vocab
                and _bare(token) not in employers)

    stripped = after.lstrip()
    if stripped[:1] in ("-", "–", "—", "|", ":", ";"):
        name = re.split(r"[,;:()\[\]|·•.]|\s[–—-]\s", stripped.lstrip("-–—|:; "), maxsplit=1)[0].split()
        return 2 <= len(name) <= 3 and all(named(token) for token in name)
    if not stripped.startswith(("(", "[")):
        return False
    inside = re.split(r"[)\]]", stripped[1:], maxsplit=1)[0].split()
    return any(named(token) for token in inside)


def _owned_next(after: str) -> bool:
    """Whether what follows a title the sources claim with a cue such as "was" or "served as" leaves it a title of its
    own: the end, a place, a time or what it was for, but not a name or a noun: "I was Staff Engineer Lin's mentor"."""
    tokens = after.split()
    if not tokens:
        return True
    first, word = tokens[0], _bare(tokens[0])
    if not word or first[:1] in ",;:.()–—-|!?[":
        return True
    return (word in PREPOSITIONS | ROLE_WORDS | SAID_OF_SELF | OWN_ING or word in ("and", "&", "then", "by", "to")
            or _dated(word))


def _own_line(after: str) -> bool:
    """Whether what follows a title opening its line or clause in the sources goes on as a fact bank's own line about the
    candidate: nothing, dates, where, when or what ("on 3 robot launches", "of the robotics group", ", 2017 – 2020",
    "(interim, 9 months)", ", a role I held for 9 months"), with no verb, no name after a comma, and no one else in it,
    as in "at Lakeshore Instruments was my first mentor" or "on my team built the simulator" (#322, #351, #366)."""
    clause = re.split(r"[.;!?|·•]|\s[–—-]\s", after, maxsplit=1)[0]
    if _names_holder(after[len(clause):]) or (clause.lstrip().startswith(("(", "[")) and _names_holder(clause)):
        return False  # "VP of Engineering - my manager", "VP of Engineering (mentor)" (#380).
    held = ROLE_HELD.search(clause)
    if held:
        if any(_denies(_bare(token)) for token in clause[held.end():].split()):
            return False
        clause = clause[:held.start()]
    # An aside that denies another title, as "(not a people manager)" or ", not a people manager," does, says nothing
    # more of this one: _denied_after has read its negative (#397).
    clause = re.sub(r"(?:(?<=\s)|^)[(\[]\s*(?:not|never)\b[^)\]]*[)\]]|,\s*(?:not|never)\b[^,;.()]*(?=,|$)", " ",
                    clause, flags=re.I)
    tokens = clause.split()
    if not tokens:
        return True
    first, word = tokens[0], _bare(tokens[0])
    if first.startswith(":"):
        # "Acting Firmware Director: 2022 – 2023", not "Acting Firmware Director: Lin".
        return all(_dated(_bare(token)) or not _bare(token) for token in [first[1:], *tokens[1:]])
    if not (first.startswith(("(", ",")) or not word or word in PREPOSITIONS | SAID_OF_SELF | OWN_ING | ROLE_WORDS
            or word in ("and", "&", "then", "later") or _dated(word)):
        return False  # A name, a noun or a verb: "Staff Engineer Priya Shah", "Staff Engineer hiring panel".
    return _plain(tokens)


def _names_holder(text: str) -> bool:
    """Whether the words after a title, in brackets or past a dash, bar or semicolon, say who held it: "(my manager)",
    "- my mentor at Northbridge Robotics", "(reference)", "; skip-level manager", but not "(interim, 9 months)", "(my
    first management role)" or "- mentor to 2 engineers" (#380)."""
    aside = re.split(r"[,;:.!?()\[\]|·•]|\s[–—-]\s", text.lstrip(" -–—([;|·•"), maxsplit=1)[0]
    words = [word for word in (_bare(token) for token in aside.split()) if word]
    if not words:
        return False
    if words[0] in ("my", "our", "his", "her", "their"):
        return any(_person_heads(words, k) for k in (1, 2))
    if any(word in ("skip-level", "skip", "dotted-line") for word in words[:3]):
        return True
    return len(words) <= 3 and words[-1] in PERSON_NOUNS - ROLE_NOUNS


def _person_heads(words: list[str], k: int) -> bool:
    """Whether the bare word at k is a word for a person that heads its phrase: "manager" in "my manager at Northbridge
    Robotics", not "staff" in "my staff role" (#380)."""
    return (k < len(words) and (words[k] in PERSON_NOUNS or words[k].removesuffix("s") in PERSON_NOUNS)
            and (k + 1 == len(words) or words[k + 1] in PREPOSITIONS | {"and", "or", "&"}))


def _plain(tokens: list[str]) -> bool:
    """Whether the words after a title say only where, when or what: no verb, no one else, nothing denied, and no name
    or aside after a comma, as in ", Dana Lee, approved the plan" or ", my skip-level, signed off"."""
    for k, token in enumerate(tokens):
        word = _bare(token)
        if not word:
            continue
        if word in PRONOUNS | RELATIVES | FIRST_PERSON | {"me", "us"} or _denies(word) or _verb_like(word):
            return False
        if word in ("my", "our", "his", "her", "their") and k + 1 < len(tokens) and (
                _bare(tokens[k + 1]) in GROUP_NOUNS or (_person_heads([_bare(token) for token in tokens[k:k + 3]], 1)
                                                         or re.search(r"[,;:.!?)\]]$", tokens[k + 1])
                                                         and _bare(tokens[k + 1]) in PERSON_NOUNS)):
            return False  # "on my team", "(my manager)", not "(my staff role)" (#380).
        if k and tokens[k - 1].endswith(",") and ((token[:1].isupper() and not _dated(word)) or word in APPOSITION):
            return False
    return True


def _as_self(after: str) -> bool:
    """Whether a clause opening "As <title>" goes on to say what the candidate did: "As Staff Engineer at Northbridge
    Robotics, I led ...", "As Staff Engineer, led ...", not "As VP of Engineering, Dana Lee approved ..."."""
    head, comma, rest = after.partition(",")
    if not comma or not _plain(head.split()):
        return False
    following = rest.split()[:1]
    if not following:
        return False
    word = _bare(following[0])
    return word in FIRST_PERSON or (following[0][:1].islower() and (_verb_like(word) or word in IRREGULAR_VERBS))


def _self_subject(words: list[str], tokens: list[str]) -> bool:
    """Whether the words of a source's clause before its cue leave the candidate its subject: none, as a fact bank
    writes ("Promoted to Staff Engineer"), "I" ("In 2022 I became ...", "At Northbridge Robotics I became ..."), a date
    ("In 2022 became ..."), "my title" ("My title was ..."), or a clause before "and" that has the same subject ("Joined
    as ... and later became ...")."""
    words = list(words)
    while words and words[-1] in OWN_FILLERS:
        words.pop()
    if not words:
        return True
    if any(word in RELATIVES for word in words):
        return False  # "Lin, whom I hired, was named ...", "I hired Lin, who later became ...".
    if words[-1] in FIRST_PERSON:
        prefix, raw = words[:-1], tokens[:len(words) - 1]
        if not prefix or raw[-1].endswith(","):
            return True
        if any(word in PRONOUNS for word in prefix):
            return False
        return prefix[-1] in BEFORE_I or _date_word(prefix[-1]) or prefix[0] in ADVERBIAL_OPENERS
    if words[-1] in ("and", "then"):
        first = words[0]
        return first in FIRST_PERSON or (first.endswith("ed") and first not in SAID_OF_SELF) or first in IRREGULAR_VERBS
    if any(_date_word(word) for word in words) and all(word in DATE_WORDS or _date_word(word) for word in words):
        return True
    if words[0] == "my":
        rest = words[1:]
        while rest and rest[0] in MY_TITLE:
            rest = rest[1:]
        if not rest or rest[0] not in TITLE_NOUNS:
            return False
        rest = rest[1:]
        # "My title at Northbridge Robotics was ...", but not "My title under Lin's manager".
        return not rest or (rest[0] in ("at", "in", "on", "with", "there") and len(rest) <= 5
                            and not any(word.endswith(("'s", "s'")) or _title_word(word) in ROLE_NOUNS | PEOPLE
                                        for word in rest))
    return False


def _labelled_others(before: list[str]) -> bool:
    """Whether the clause holding a title opens after a label naming someone else: "Mentor: Distinguished Engineer Lin",
    "References: Head of Firmware Dana Lee"."""
    floor = max(len(before) - CLAUSE_WORDS, 0)
    start = next((i for i in range(len(before) - 1, floor - 1, -1) if CLAUSE_END.search(before[i])), None)
    if start is None or not before[start].endswith(":"):
        return False
    begin = next((i + 1 for i in range(start - 1, max(start - 8, 0) - 1, -1) if CLAUSE_END.search(before[i])),
                 max(start - 7, 0))
    return any(_title_word(word) in PEOPLE_LABELS | ROLE_NOUNS for word in before[begin:start + 1])


def _about_others(row: str) -> bool:
    """Whether a line opens with a label naming someone else, or names a reference: "Reference: Dana Lee, VP of
    Engineering, ..." (#322)."""
    label = re.match(r"([^:]{1,40}):", _title_line(row))
    words = {_title_word(word) for word in (label.group(1).split() if label else [])}
    return bool(words & (PEOPLE_LABELS | ROLE_NOUNS)) or bool(re.search(r"\breferee|\breferences?\b", row, re.I))


# Whose a title is (s2-warn). A title a draft gives that the record doesn't hold is read from its own sentence, one of
# three ways: CLAIMED, where the sentence says plainly that it's the candidate's, which blocks the draft; OTHERS_TITLE,
# where it says plainly that it's someone else's, which passes; and UNSURE, anything else, which passes with a warning
# that quotes it, for the writer to check. Each way is a short list of shapes below, so a writer can tell what a line
# will get, and a line can always say more plainly whose a title is.
CLAIMED, OTHERS_TITLE, UNSURE = "claimed", "others", "unsure"
# A title a later clause points back to as held, as "...; I held that title" does, where "that title" may as well be
# another the sentence names: _claims weighs which it may be (#477).
POINTED = "pointed"
# How far back from a title, and on from it, its sentence is read. A shape that says whose it is stands close to it,
# and a long line costs, for each title, what a short one does (#369).
FRAME_CHARS = 160
# Where a sentence ends: a full stop, question or exclamation mark, and whatever closes after it, before a space.
SENTENCE_BREAK = re.compile(r"[.!?][\"'”’)\]]*(?:\s+|$)")
# What may open a sentence before its first word: a list's bullet or number, a quotation mark, or the comma or dash left
# where the candidate's name was taken off a signature line.
_OPENING = r"(?:\s*(?:[-+*•]|\d{1,2}[.)])\s+|\s*[,—–|]\s*)?[\"'“‘(]*"
# Words that may stand between what claims a title and the title: "I was the first VP", "became our acting VP", "served
# as Globex's VP", "I was one of the directors", "I was briefly VP". Only these, or after "a" or "the" the words below,
# so "I was told the VP" isn't a claim.
_FRAME_WORDS = DESCRIPTORS | {"first", "only", "sole", "new", "founding", "acting", "interim", "permanent", "official",
                              "youngest", "then", "current", "very", "former", "eventual", "full-time", "part-time",
                              "de", "facto", "own", "lead", "senior", "junior", "deputy", "last", "next", "both", "all",
                              "practising", "practicing", "retired", "qualified", "working"}
# Words that hedge a title, or say it's still to come, which no word describing its holder is: "a would-be VP", "an
# unofficial VP", "the incoming VP".
_HEDGED = "|".join(sorted(DENIALS | HEDGES | {"hardly", "barely", "scarcely", "nearly", "almost", "supposedly", "allegedly",
                                              "reportedly", "apparently", "seemingly", "only", "self", "pretend", "fake",
                                              "faux", "mock", "shadow", "titular", "honorary", "incoming", "upcoming",
                                              "budding", "presumptive", "designate", "elect", "intended", "hoped"}))
# Words that describe a title's holder, which stand between what claims it and the title without hiding the claim: "a
# hands-on VP", "a well-regarded director", "a newly promoted VP", and the frame's own words above.
_HOLDER_WORD = (rf"(?:hands\s+o(?:n|ff)|well\s+(?-i:[a-z])[\w'’]*|(?!(?:{_HEDGED})\b)\w+ly(?:\s+(?-i:[a-z])\w*(?:ed|en)\b)?"
                rf"|{'|'.join(sorted(_FRAME_WORDS))})")
# After "a", "the" or the like, any word in lowercase that isn't a hedge or a word that starts another phrase describes
# the holder too: "I was a strategic VP", "I served as the team's newest director". "I was told the VP", "I was a fan of
# the VP" and "I was the engineer the CTO trusted" still claim nothing.
_ANY_HOLDER_WORD = rf"(?:{_HOLDER_WORD}|(?!(?:{'|'.join(sorted(TITLE_STOPS))}|{_HEDGED})\b)(?-i:[a-z])[\w'’]*)"
_GAP = (r"(?:\s+(?!(?:hardly|barely|scarcely|nearly|almost|supposedly|allegedly|only)\b)(?:\w+ly|always|once|ever|still|"
        r"again|twice|also|already))?(?:\s+(?:one\s+of|among|amongst))?(?:\s+(?:a|an|the|this|that|its|their|his|her|our|your|my|\d+|two|three|"
        r"four|five|six|seven|eight|nine|ten)(?:(?:\s+[\w&-]+){1,3}?(?:['’]s|s['’]))?(?:\s+" + _ANY_HOLDER_WORD + r"){0,4}"
        r"|(?:(?:\s+[\w&-]+){1,3}?(?:['’]s|s['’]))?)"
        rf"(?:\s+{_HOLDER_WORD})*\s+")
# The candidate as the subject, and the words that may stand between it and the verb: "I have also been", "we were".
_SELF = r"(?:\b(?-i:I)(?:['’](?:ve|d|m))?|\bwe(?:['’](?:ve|d|re))?)"
_AUX = (r"(?:\s+(?:have|has|had|will|would|also|then|later|eventually|soon|once|already|still|always|officially|"
        r"formally|ultimately|finally|previously|recently|first|just|only|now|since|both|all|each|ever|long|in\s+fact|"
        r"went\s+on\s+to|got\s+to|came\s+to|grew\s+to|"
        # Not a hedge, which says it wasn't so: "I nearly became VP", "I was supposedly promoted" (adv-plain).
        r"(?!(?:hardly|barely|scarcely|nearly|almost|supposedly|allegedly|reportedly|apparently|seemingly)\b)\w+ly))*")
# What a sentence may open with before its verb when it has no subject, as a resume's lines don't: "In 2019, served
# as ...", "Later promoted to ...".
_LEADING = (r"(?:(?:in|from|since|by|during|after)\s+(?:\w+\s+)?(?:19|20)\d\d\s*,?\s+|(?:then|later|eventually|"
            r"previously|formerly|briefly|also|now|most\s+recently|recently|subsequently|finally)\s*,?\s+)?")
# A line or sentence that opens with words that describe a title's holder before the title, as a resume's bullet may:
# "Hands-on VP of Engineering for 3 robot launches", "Newly promoted VP of Engineering, led ...". Not where it sets off
# whom it's said of after it, as "Newly promoted VP of Engineering, Dana Lee asked me ..." does.
HOLDER_OPENING = re.compile(rf"\x02{_LEADING}(?:{_HOLDER_WORD}\s+)+", re.I)
# Verbs that give the title after them to their subject: "I was", "I became", "I was named".
_BEING = (r"(?:['’]m|\s+(?:am|was|were|been|be|became|become|remained|remain|stayed|stay))"
          r"(?:\s+(?:named|made|appointed|elected|titled|designated|confirmed|promoted|hired|recruited|employed|engaged|"
          r"retained|selected|chosen|picked|tapped|installed|brought\s+on|taken\s+on|kept\s+on)(?:\s+(?:as|to|into))?)?")
# Verbs that move someone into the title after them: "promoted to", "rose to", "stepped up to", "promoted again to",
# "promoted in 2020 to", "worked my way up to", "went from engineer to", "earned promotion to", "re-titled to",
# "hired into" (adv-plain).
_MOVED = (r"(?:(?:promoted|elevated|advanced|moved\s+up|stepped\s+up|stepped|moved|rose|risen|progressed|graduated|"
          r"bumped\s+up|went\s+on|climbed|transitioned|grew|worked\s+(?:my|our)\s+way\s+up|re[-\s]?titled|re[-\s]?graded|"
          r"reclassified|upgraded|(?:earned|won|got|received|secured|gained)\s+(?:(?:a|an|the|my|our|early|quick|rapid)\s+)*"
          r"promotion|(?:hired|recruited)(?=\s+into))(?:\s+back|\s+\w+ly|\s+again|\s+twice|\s+in\s+(?:\w+\s+)?(?:19|20)\d\d)*"
          r"(?:\s+(?:from|through)\s+[^,;:()]{1,60}?)?|went\s+from\s+[^,;:()]{1,60}?)\s+(?:to|into)"
          r"(?:\s+(?:the\s+)?(?:role|position|title|rank|post|level|job)\s+of)?")
# Verbs a line with no subject opens with that give the title after "as": "Served as", "Joined Globex as".
_OPENING_VERB = r"(?:\w+ed|began|came|ran|led|spent|took|went|grew|rose|stood|held|made|got|won|kept|left|built)"
_TITLE_OF = r"(?:\s+(?:the|a|an|my|that|this))?\s+(?:title|role|position|rank|post|job)\s+of"
# "Six years as a nurse", "Being an anaesthetist", "Having been a director": claims whatever follows the title.
_YEARS_AS = (r"(?:\x02|[,;:(]\s*|\b(?:and|with|after|over)\s+)(?:(?:those|these|the|my|our|all|first|last)\s+)*"
             r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|"
             r"eleven|twelve|fifteen|twenty|many|several|a\s+few)\+?\s+(?:years?|months?|decades?)(?:\s+(?:of\s+)?"
             rf"(?:experience|work|service))?\s+as{_GAP}\Z"
             # "The years I spent as a nurse", "the time I served as VP" (adv-plain).
             r"|(?:\x02|[,;:(]\s*|\b(?:and|with|after|over)\s+)(?:(?:those|these|the|my|our|all|first|last|\d+|one|two|three|"
             r"four|five|six|seven|eight|nine|ten|many|several|few)\s+)*(?:years?|months?|decades?|time|days|stint|tenure|"
             rf"spell)\s+(?:(?-i:I)|we)\s+(?:spent|served|worked|was|were|had)\s+as{_GAP}\Z")
_BEING_OPENING = (rf"\x02{_LEADING}(?:having\s+been|being)(?:\s+(?:named|made|appointed|promoted|elected)(?:\s+(?:as|to))?)?"
                  rf"{_GAP}\Z")
# Each reads the sentence up to the title, which starts where the last space matched ends.
CLAIM_FRAMES = re.compile(
    # "I was the VP", "we became directors", "I was named VP", "I've been one of the directors".
    rf"{_SELF}{_AUX}{_BEING}{_GAP}\Z"
    # With no subject, as a resume's lines have none: "Became their CTO", "Was, in 2020, the VP", "Twice named VP".
    rf"|{_BEING_OPENING}"
    rf"|\x02{_LEADING}(?:\w+ly\s+|twice\s+|once\s+)?(?:was|became|remained|stayed|named|made|appointed|elected)"
    rf"(?:\s*,[^,;:]{{0,30}},)?(?:\s+(?:named|made|appointed|promoted|elected)(?:\s+(?:as|to))?)?{_GAP}\Z"
    # "I, the VP of Engineering, approved", "Myself (the VP)": the candidate with the title set off after.
    r"|(?:(?:\x02|[,;:]\s*)(?-i:I)|\b(?:myself|me))\s*(?:,|\(|—|–|\s-)\s*(?:(?:the|a|an|our|their|its)\s+)?\Z"
    # "Principal firmware engineer, formerly engineering director": a line that opens with what you are.
    rf"|\x02{_LEADING}(?!(?:my|our|the|his|her|their|your)\b)(?=[^,]*\b(?-i:[a-z]))[^,;:]{{1,60}},\s*(?:formerly|former|ex)(?:\s+|-)\Z"
    # "I was not only the software lead but also the VP", "Not just a manager but the director".
    rf"|(?:{_SELF}{_AUX}{_BEING}\s+|\x02{_LEADING})(?:not|never)\s+(?:only|just|merely|simply)\b[^.;]{{0,60}}?\bbut"
    rf"(?:\s+also)?{_GAP}\Z"
    # "I held leadership roles, including VP of Engineering".
    rf"|{_SELF}{_AUX}\s+(?:held|had)\s+[^.;]{{0,40}}?\b(?:roles|titles|positions)\b[^.;]{{0,20}}?(?:including|such\s+as|"
    rf"like|as)(?:\s+(?:the|a|an))?\s+\Z"
    # "I served as VP", "I joined Globex as VP", and on a line with no subject, "Served as VP", but not "such as", "as
    # well as" or "the same as".
    rf"|(?:{_SELF}|\x02{_LEADING}{_OPENING_VERB}\b)[^,;:()\x02]{{0,80}}?(?<!\bsuch)(?<!\bwell)(?<!\bsame)\s+as{_GAP}\Z"
    # "I was promoted to VP", "we rose to director", and with no subject, "Promoted to VP".
    rf"|(?:{_SELF}{_AUX}(?:\s+(?:was|were|been|got|get){_AUX})?|\x02{_LEADING}(?:(?:within|after|in|over)\s+[^,;:()]{{1,40}}?"
    rf"\s*,?\s+|[\w-]+\s+(?:years?|months?)\s+later\s*,?\s+)?(?:was\s+|got\s+)?|,\s*then\s+)\s*{_MOVED}{_GAP}\Z"
    # "made me VP", "hired me as VP", "promoted me to VP", "gave me the title of VP".
    r"|\b(?:made|named|appointed|promoted|hired|recruited|brought|took|taken|employed|engaged|elected|kept|retained|had|"
    r"confirmed|selected|chose|picked|tapped|installed|gave|given)\s+(?:me|us)(?:\s+(?:on|in|aboard|back))?"
    rf"(?:\s+(?:as|to|into)|{_TITLE_OF})?{_GAP}\Z"
    # "called me their VP", "introduced me as VP", "listed me as VP" (adv-who), but not "introduced me to the VP".
    rf"|\b(?:called|calls|dubbed|nicknamed|titled|styled|listed|introduced|billed|credited|announced|named)\s+(?:me|us)"
    rf"(?:\s+as)?{_GAP}\Z"
    # "I was one of two engineers promoted to VP", "I'm no longer a director", "I have never been less than a director",
    # "I was nothing but a director" (adv-plain).
    rf"|{_SELF}{_AUX}{_BEING}\s+(?:one|each|both|all|among|amongst)(?:\s+of)?\s+[^,;:.!?]{{0,40}}?\s+(?:promoted|elevated|named|"
    rf"appointed|made|hired|recruited|moved\s+up)\s+(?:to|as|into){_GAP}\Z"
    rf"|{_SELF}{_AUX}{_BEING}\s+(?:no\s+longer|not\s+any\s+longer|nothing\s+(?:but|less\s+than|short\s+of)|no\s+less\s+than|"
    rf"none\s+other\s+than){_GAP}\Z"
    rf"|{_SELF}{_AUX}(?:\s+(?:not|never)|n['’]t)(?:\s+(?:been|be|was|were|am|is|are|ever))*\s+(?:less\s+than|"
    rf"anything\s+(?:less\s+than|but|other\s+than|short\s+of)|other\s+than|short\s+of){_GAP}\Z"
    # "Six years as a nurse taught me ...", opening its sentence or clause.
    rf"|{_YEARS_AS}"
    # "Principal Firmware Engineer and former VP", "Former VP of Engineering at Globex".
    rf"|(?:\x02{_LEADING}|\b(?:and|&)\s+)(?:former|formerly|ex)(?:\s+|-)\Z", re.I)
# "my role as VP", "in my time as director", "my promotion to director", "my years as a nurse": whatever follows.
MY_AS_FRAME = re.compile(r"\b(?:my|our)\s+(?:[\w&-]+\s+){0,3}?(?:role|title|position|job|post|time|years?|days|stint|tenure|"
                         rf"career|spell|promotion|appointment|elevation|move|step|rise|experience|background|work)(?:\s+up)?"
                         # "My time at Globex Automation as VP" (adv-plain).
                         rf"(?:\s+(?:at|with|in|on|for)\s+[^,;:()]{{1,60}}?)?\s+(?:as|to|into){_GAP}\Z",
                         re.I)
CLAIMED_WHATEVER_FOLLOWS = re.compile(rf"{_YEARS_AS}|{_BEING_OPENING}", re.I)
# "As VP, I ...": "as" opening a sentence or clause, where what follows the title bears it out.
AS_OPENING = re.compile(rf"(?:\x02|[,;:—–(]\s*|\b(?:and|but|then|later|so|now|while|when|where)\s+)as{_GAP}\Z", re.I)
# After "As VP": what bears out that the title is the candidate's, the candidate as the subject, as "As VP, I ..." has,
# or on a line with no subject, a verb, as "As VP, led ..." has. "As the VP asked, I ..." is no claim.
AS_BORNE_OUT = re.compile(r"(?:\s+(?:at|for|with|in|on|of|from|during|since|until|over|across)\b[^,;.]{0,80}?)?"
                          rf"(?:\s*,\s*|\s+)(?:(?-i:I)\b|we\b|my\b|our\b|[a-z]+(?:ed|t)\b|(?:{'|'.join(sorted(IRREGULAR_VERBS))})\b)",
                          re.I)
# Frames that claim a title where a word for it follows, or where "the title of" comes before it: "I held the VP
# role", "took the director job", "held the title of VP".
HOLDING_FRAME = re.compile(rf"(?:{_SELF}{_AUX}\s+|\x02{_LEADING})(?:held|hold|holds|had|have|assumed|assume|took|take|"
                           rf"accepted|accept|earned|filled|fill|inherited|landed|won|got|secured|kept|retained|"
                           rf"stepped\s+into|took\s+on|moved\s+into|occupied|"
                           # "I carry the VP title", "Received the VP title", "I was given the VP title", "I hold the
                           # title VP of Engineering" (adv-plain).
                           rf"carry|carries|carried|bear|bears|bore|wear|wears|wore|received|receive|"
                           rf"(?:(?:was|were|been|got|get)\s+)?(?:given|awarded|granted|handed|assigned))"
                           rf"(?:({_TITLE_OF})|(?P<bare>(?:\s+(?:the|my|that|this))?\s+(?:title|role|position|rank|job)))?{_GAP}\Z",
                           re.I)
# "My VP of Engineering role", "my matron years": "my" before the title and a word for it after.
MY_FRAME = re.compile(rf"\b(?:my|our)(?:\s+(?:{'|'.join(sorted(MY_TITLE | {'old'}))}))?\s+\Z", re.I)
# A word for a role after a title: "the VP role", "my director years".
ROLE_NOUN_AFTER = re.compile(r"\s+(?:role|title|position|job|post|seat|rank|level|chair|mantle|duties|experience|"
                             r"background|years|days|tenure|stint|career)\b", re.I)
# After a job, words that make it what someone is like: "a scientist at heart" (#421).
NOT_A_JOB = re.compile(r"\s+(?:at\s+heart|by\s+nature)\b", re.I)
# Words before a title that say it wasn't held as a job, or was set against one held: "I volunteer as a tutor", "as
# software lead rather than as the director".
UNPAID_OR_INSTEAD = re.compile(r"\bvolunteer\w*\b[^,;:.]*\Z|\b(?:rather\s+than|instead\s+of)\s+(?:as\s+)?"
                               r"(?:(?:a|an|the|their|my)\s+)?\Z", re.I)
# What may follow a title that ends its phrase: the end, punctuation, a preposition or conjunction, a date, or "I".
TITLE_ENDS = re.compile(r"\s*(?:$|[,.;:!?)\[\]—–(|·]|\s-\s)|\s+(?:at|for|with|in|on|of|from|during|since|until|till|via|"
                        r"between|over|across|and|or|but|before|after|when|while|where|then|through|to|by|under|"
                        r"within|inside|again|too|now|today|already|myself|ourselves|(?-i:I)|we|who|that|which|"
                        r"(?:19|20)\d\d)\b",
                        re.I)

# The shapes that give a title to someone else, read where nothing claims it.
_PEOPLE_DET = (r"(?:(?:one|some|each|two|three|several|many|most|all|both)\s+of\s+(?:the|our|their|your|his|her|its|my)|"
               r"the|a|an|our|their|your|his|her|its|my|\d+|two|three|four|five|six|seven|eight|nine|ten|several|"
               r"some|many|both|each|every|all|various|[\w-]+['’]s|[\w-]+s['’])")
# Words that may describe the title between those and it: "the warehouse operations manager", "a senior engineer".
_FREE = (r"(?:\s+(?!(?:other|fellow|peer|peers|to|of|in|on|at|for|with|by|as|and|or|but|not|never|me|myself|us|i|we|was|"
         r"were|is|are|am|be|been|became|become|becomes|remained)\b)[a-z][\w'’-]*){0,3}")
# "reported to the VP", "worked with the plant's operations manager", "a dashboard for the fleet director".
TOWARD = re.compile(rf"\b(with|to|for|under|alongside|beside|by|towards?|including|like|such\s+as|"
                    rf"(?:team|group|staff|crew|squad|cohort)\s+of)(?:\s+{_PEOPLE_DET})?{_FREE}(?:\s+(?:and|or|&){_FREE})?\s+\Z",
                    re.I)
# "Hired a quality engineer", "briefed the head of manufacturing", "trained 2 field technicians".
ATTRIBUTED = re.compile(rf"\b(?:{'|'.join(sorted(ATTRIBUTIONS))})(?:\s+{_PEOPLE_DET})?{_FREE}\s+\Z", re.I)
# "Our CTO approved", "Later, the VP of Engineering asked me": the title as the subject of what someone did.
DOER = re.compile(rf"(?:\x02|[,;:—–]\s*|\b(?:and|but|so|when|after|before|since|once|while|until|because|if|though|"
                  rf"although)\s+)(?:(?:later|then|eventually|soon|also|meanwhile|finally|once|initially|next|"
                  rf"in\s+(?:19|20)\d\d)\s*,?\s+)?(?:{_PEOPLE_DET}){_FREE}\s+\Z", re.I)
DID = re.compile(rf"(?:\s+(?:at|of|on|from|in)\s+[^,.;:()]{{0,40}}?"
                 rf"|\s+(?-i:I)\s+(?!(?:replaced|succeeded|relieved|followed|became|was|am)\b)[a-z]+"
                 rf"|\s+(?:and|&)\s+(?!(?-i:I)\b|me\b)"
                 rf"[^,.;:()]{{0,40}}?)?\s+(?:(?:also|then|later|quickly|personally|eventually|soon|first|once|still|often|always|"
                 rf"regularly)\s+)?({'|'.join(sorted(OTHER_VERBS))}|[a-z]+ed|(?:will|would|can|could|may|might)"
                 rf"(?!\s+(?:be|become|remain|stay)\b))\b", re.I)
# A title set off by commas, brackets or dashes after the person it's said of, or before their name, with what they
# did after it: "My manager, the VP of Engineering, asked me", "Dana Lee (then VP of Engineering) asked me", "Our VP
# of Engineering, Dana Lee, approved".
@functools.cache
def _set_off_before() -> re.Pattern[str]:
    """SET_OFF_BEFORE, compiled once PERSON_NOUNS, below, is."""
    return re.compile(r"(?:\x02|[,;:]\s*|\b(?i:when|after|before|since|once|while|until|because)\s+)"
                      r"(?:((?-i:[A-Z][a-z][\w'’-]*)(?:\s+(?-i:[A-Z][\w'’-]+)){1,3})|(?:my|our|the|their|his|her)"
                      r"(?:\s+[\w'’-]+){0,2}\s+(" + "|".join(sorted(PERSON_NOUNS - {"predecessor"})) + r"))"
                      r"\s*(?:,|\(|—|–|\s-)\s*(?:(?:the|our|their|his|her|my|a|an|then|now|former)\s+)*"
                      r"(?:[a-z][\w'’-]*\s+){0,2}\Z", re.I)


SET_OFF_AFTER = re.compile(r"(?:\s+(?:at|of|for)\b[^,()—–]{0,40})?\s*(?:,|\)|—|–|\s-)"
                           r"(?:\s*(?-i:[A-Z][\w'’-]+)(?:\s+(?-i:[A-Z][\w'’-]+)){0,3}\s*,)?", re.I)
NAME_THEN_SET_OFF = re.compile(r"\s*,\s*(?-i:[A-Z][\w'’-]+)(?:\s+(?-i:[A-Z][\w'’-]+)){0,3}\s*,", re.I)
# Someone else said to hold it: "My mother was a doctor", "Dana Lee became the VP of Engineering". Said of the
# candidate's own name, it's a claim: "Alex Rivera was the VP of Engineering".
_SAID_TO_BE = (r"\s+(?:also\s+|later\s+|then\s+|soon\s+|now\s+|once\s+|briefly\s+|eventually\s+)?"
               r"(?:(?:was|is|were|are|became|becomes|remained|had\s+been|has\s+been|went\s+on\s+to\s+become)"
               r"(?:\s+(?:now|still|later))?|(?:worked|works|trained|trains|is\s+training|was\s+training|served|serves)"
               r"\s+as)\s+(?:(?:one|some|each|two|three|several|many|most|all|both|any)\s+of\s+)?"
               r"(?:(?:a|an|the|our|their|his|her)\s+)?(?:(?:\d+|two|three|four|five|six|seven|eight|nine|ten)\s+)?\Z")
OTHER_SUBJECT = re.compile(r"(?:\x02|[,;:]\s*|\b(?:and|but)\s+)(?:(?:my|our|his|her|their|your)\s+(?!(?:role|title|job|"
                           r"position|post|rank)\b)[\w'’-]+|(?P<name>(?-i:[A-Z][a-z][\w'’-]*\s+[A-Z][\w'’-]+))|she|he|they)"
                           + _SAID_TO_BE, re.I)
# A title set off right after a name, or right before one: "Alex Rivera, our VP of Engineering,", "Our VP of
# Engineering, Alex Rivera, approved". Said of the candidate's own name, it's theirs (adv-who).
OWN_BEFORE = re.compile(r"((?-i:[A-Z][\w'’.-]*)(?:\s+(?-i:[A-Z][\w'’.-]*)){0,3})\s*(?:,|\(|—|–|\s-)\s*"
                        r"(?:(?:the|our|their|his|her|my|a|an|then|now|former|later|also)\s+)*\Z", re.I)
# Either may come after where the title was held: "Our VP of Engineering at Globex Automation, Alex Rivera,".
_HELD_WHERE = r"(?:\s+(?:at|for|of|with|in|on)\s+[^,;:()—–]{1,60}?)?"
OWN_AFTER = re.compile(rf"{_HELD_WHERE}\s*(?:,|\(|—|–|\s-)\s*"
                       r"((?-i:[A-Z][\w'’.-]*)(?:\s+(?-i:[A-Z][\w'’.-]*)){0,3})\s*(?:,|\)|—|–|\s-|[.;!?]|$)", re.I)


def _organization(name: str) -> bool:
    """Whether a name as written is an organization's: words in capitals, the last one a word organizations end with,
    as in "Madison Robotics" or "Larkmoor Health" (adv-role)."""
    words = name.split()
    return (0 < len(words) <= 6 and all(word[:1].isupper() or word[:1].isdigit() or word in ("&", "of", "and") for word in words)
            and _bare(words[-1]) in (ORGANIZATION_WORDS | {"trust", "hospitals"}) - {"team", "department", "board"})


def _own_name(name: str, own: frozenset[str]) -> bool:
    """Whether a name as written is the candidate's own: each of its words among `own`, and not an employer's, as one
    ending in "Robotics" or "Trust" is."""
    words = [_bare(word) for word in name.split()]
    return bool(words) and all(word in own for word in words) and words[-1] not in ORGANIZATION_WORDS | {"trust", "hospitals"}


# "... who was the VP of Engineering": whose it is depends on whom "who" is said of (see _who_reading).
WHO_WAS = re.compile(r"\bwho" + _SAID_TO_BE, re.I)
# A sentence that answers a question about who held a title with the candidate: "Who was the VP? Me." (adv-who).
SELF_ANSWER = re.compile(r"\s*(?:(?:(?:it|that)\s+was|the\s+answer(?:\s+is|\s*:)|answer\s*:)\s+)?(?:me|myself|yours\s+truly|"
                         r"(?-i:I)(?:\s+(?:was|did|am|do|have|had))?)\s*(?:[.!,;]|$)", re.I)
# Words that can't stand in the noun phrase "who" is said of, so that a phrase with one isn't it: "I was mentored by an
# engineer who ...", "I was told an engineer who ...".
WHO_STOPS = {"to", "with", "on", "in", "at", "by", "from", "as", "that", "which", "for", "of", "under", "over", "about",
             "into", "through", "after", "before", "while", "when", "where", "because", "but", "so", "if", "than", "and",
             "or", "nor", "like", "unlike", "alongside", "beside", "among", "between", "against", "toward", "towards",
             "via", "per", "without", "within", "told", "asked", "said", "not", "never", "no", "the", "a", "an", "my",
             "our", "your", "his", "her", "their", "its", "me", "you", "him", "them", "us", "it", "this", "these",
             "those"}
# "My title was Director": what the candidate's role was called, where it was or for whom: "My title at Globex
# Automation was ...", "My role with Brackenfold Care Group was ..." (#477).
MY_TITLE_WAS = re.compile(r"\b(?:my|our)\s+(?:[\w-]+\s+)?(?:role|title|position|job|post|rank)(?:\s+(?:(?:at|with|for|in)\s+\S+"
                          r"(?:\s+\S+){0,3}?\s+)?(?:was|is|became|had\s+been|has\s+been)\s+|\s*[,(:—–]\s*)(?:(?:a|an|the)\s+)?\Z",
                          re.I)
# The candidate right after a title, or after the place it was held: "the VP of Engineering (me)", "(my title then)",
# "Our VP of Engineering at Globex Automation, yours truly,".
SELF_NEXT = re.compile(rf"{_HELD_WHERE}(?:\s*\(\s*(?:(?-i:I)\b|me\b|myself\b|yours\s+truly\b|my\s+(?:title|role|job|position)\b)|"
                       r"\s*(?:,|[—–]|\s-)\s*(?:me|myself|yours\s+truly)\s*(?:[,.;)—–]|\s-|$))", re.I)
# A title opening its sentence and set off before "I" as what the candidate is or was: "A former VP of Engineering, I
# now advise startups", "Our former Test Engineering Manager, I now coach teams", "While VP of Engineering, I led the
# bench", "After becoming VP of Engineering, I led 3 launches", "Once promoted to director, led 3 launches" (adv-who).
# "After the VP of Engineering, I spoke" sets off no title of the candidate's, so "after" needs a verb after it.
_BECOMING = (r"(?:becoming|being|having\s+been|having\s+become|serving\s+as|working\s+as|acting\s+as|hired\s+as|"
             r"recruited\s+as|brought\s+(?:on|in)\s+as|promoted\s+to|elevated\s+to|named|appointed|elected|made|"
             r"(?:(?:my|a|the|an)\s+)?(?:promotion|elevation|appointment|move|transition)\s+(?:to|as|into))")
OPENING_SELF = re.compile(
    r"\x02(?:(?P<joined>while|whilst|when|once|though|although|even\s+as|then|now|still|formerly|already|newly|"
    r"recently|later|eventually|briefly)\s*,?\s+)*"
    rf"(?:(?:after|since|before|upon|on|until|once|while|when)\s+(?P<verb>{_BECOMING})\s+|(?P<bare>{_BECOMING})\s+)?"
    r"(?:(?:a|an|the|our)\s+|(?-i:[A-Z][\w&'’.-]*)(?:\s+(?-i:[A-Z][\w&'’.-]*)){0,3}['’]s?\s+)?"
    r"(?:(?:former|then|now|first|new|newly|founding|acting|interim|longtime|long-time|one-time|onetime|sole|only|"
    r"youngest|ex)[\s-]+)*\Z", re.I)
# After such a title: a place or an employer, then "I" or "we" after a comma, and no "I think," that sets "I" apart.
_OPENING_TAIL = r"(?:\s+(?:at|for|of|with|in|on|from|across|over|during|since|until)\s+[^,;:.!?]{1,60}?)?\s*,\s*"
OPENING_SELF_AFTER = re.compile(rf"{_OPENING_TAIL}(?:(?-i:I)|we)\b(?!(?:['’]\w+)?(?:\s+\w+){{1,2}}\s*,)", re.I)
# After "While VP of Engineering," or "After becoming VP of Engineering,", a resume's verb with no subject says so too.
OPENING_DONE_AFTER = re.compile(rf"{_OPENING_TAIL}(?:(?:(?-i:I)|we|my|our)\b(?!(?:['’]\w+)?(?:\s+\w+){{1,2}}\s*,)|"
                                rf"[a-z]+ed\b|(?:{'|'.join(sorted(IRREGULAR_VERBS))})\b)", re.I)


@functools.cache
def _my_thing_said() -> re.Pattern[str]:
    """MY_THING_SAID, compiled once PERSON_NOUNS, below, is: something of the candidate's that bears their title,
    saying it: "My badge said Test Engineering Manager", "My LinkedIn says VP of Engineering" (adv-who). "My manager
    said ..." is someone else's words."""
    people = "|".join(sorted(PERSON_NOUNS | PEOPLE))
    return re.compile(rf"\b(?:my|our)\s+(?:(?!(?:{people})\b)[\w'’-]+\s+){{1,5}}(?:said|says|read|reads|showed|shows|"
                      rf"listed|lists|stated|states|gave|gives|named|names|called|calls|described|describes)\s+"
                      rf"(?:me\s+(?:as\s+)?)?(?:(?:a|an|the|my|our)\s+)?\Z", re.I)
# "Dana Lee, our VP of Engineering," and "Dana Lee, then VP of Engineering": a title set off after a person's name,
# with the word before the name, which mustn't make it an employer, as "at" and "joined" do.
NAMED_BEFORE = re.compile(r"(?:^\x02?|\s)(\S+\s+)?((?-i:[A-Z][\w'’-]+)(?:\s+(?-i:[A-Z][\w'’-]+)){0,3}),\s+"
                          r"(?:(?:the|our|their|his|her|its|my|your|a|an|then|now|former|later)\s+)+"
                          r"(?:[a-z][\w-]*\s+){0,2}\Z")
# Words before the name that make it someone the candidate worked with: "reported to Dana Lee, our VP".
PERSON_LEADS = {"to", "with", "under", "by", "for", "alongside", "beside"} | ATTRIBUTIONS
SET_OFF_END = re.compile(r"\s*(?:,|[.;:!?)]|$)|\s+(?:and|at|for|of|with|in)\b", re.I)
# "I was never a people manager.": a negative right before the title, which ends its sentence or a bracket.
DENIED = re.compile(r"(?:\bnot|\bnever|n['’]t|\banything\s+but)\s+(?:(?:been|be|held|had|hold|have|was|were|am|is|are|a|an|"
                    r"the|their|his|her|its|your|title|role|position|post|of|officially|formally|yet|really|ever|"
                    r"actually|once)\s+){0,5}\Z", re.I)
# What may follow a denied title: the end of its sentence or clause, with nothing after that says it was held after
# all, as "until", "became one" or "promoted" would.
DENIAL_ENDS = re.compile(r"(?:\s+(?:yet|either|title))?\s*(?:[.!?)\]]|$|[,;:—–]|\s-\s|\s+(?:but|though|although|and)\b)",
                         re.I)
HELD_AFTER_DENIAL = re.compile(r"\b(?:until|till|became|become|promoted|named|appointed|made|now|later\s+was|then\s+was|"
                               r"in\s+practice|in\s+effect|in\s+all\s+but)\b|\b(?-i:I)\s+(?:was|am|did|were)\s*[.!?]?\s*$|"
                               r"\b(?:held|had|took)\s+(?:it|that|the\s+(?:role|title|job))\b", re.I)
# "The ward sister and I ran the reviews": a title right before "and I".
AND_I = re.compile(r"\s+(?:and|&)\s+(?:(?-i:I)|me|myself)\b", re.I)
# Words for the candidate in a sentence, which a plural title may put them among.
SELF_IN_SENTENCE = re.compile(r"\b(?-i:I)\b|\b(?:me|myself|we|us|ourselves)\b", re.I)
# What puts the candidate among the people a plural title names: "one of the directors", "like other directors".
AMONG = re.compile(r"(?:\b(?:one|each|some|all|many|most|several|both|any|none|either|neither|two|three|four|five)\s+of|"
                   r"\x02of|\bamong|\bamongst|\bas)\s+(?:(?:the|my|our|\d+|two|three|four|five|six|seven|eight|nine|ten|"
                   r"both|all)\s+){0,2}\Z|\b(?:other|fellow|peer|peers)\s+(?:[\w-]+\s+){0,2}\Z", re.I)
# Words before "for the ... role" that say it was recruited for, not held: "Interviewed candidates for the staff
# engineer role".
RECRUITED_FOR = re.compile(rf"\b(?:{'|'.join(sorted(RECRUITING))})\b[^,;:]*\bfor\s+(?:the|a|an)\s+(?:[\w'’-]+\s+){{0,3}}\Z",
                           re.I)
# Negatives, of which a plain denial has one: "I was never not the VP" denies nothing.
NEGATIVES = re.compile(r"\b(?:not|never|nor|neither)\b|n['’]t\b", re.I)
# Words that make a denial about what kind of holder, not the title: "not a bad people manager".
EVALUATIVE = DESCRIPTORS | {"bad", "typical", "figurehead", "poor", "terrible", "mere", "nominal", "so-called", "glorified",
                            "average", "ordinary", "weak", "lousy", "usual", "traditional", "classic"}
# Words before a title's possessive that take over what's its holder's: "took over the VP's team".
TAKES_BEFORE = re.compile(rf"\b(?:{'|'.join(sorted(TAKES))})(?:\s+over)?\s+(?:the|a|an|our|their|his|her|its|my)?\s*\Z",
                          re.I)
# Words before "to" that move someone into what follows: "promoted to the role", "went from engineer to the director".
MOVED_BEFORE = re.compile(r"\b(?:from|re[- ]?titled|regraded|reclassified|promoted|elevated|advanced|moved|stepped|rose|risen|progressed|graduated|went|"
                          r"grew|transitioned|returned|switched|changed|climbed|bumped|appointed|named|elected)\b", re.I)
# Words before "for" that make what follows the candidate's to stand in: "stepped in for the VP", "covered for the VP".
STANDS_IN = re.compile(rf"\b(?:{'|'.join(sorted(STAND_IN))})\s+for\s+\S+(?:\s+\S+){{0,3}}\s+\Z", re.I)
# Words a title owns that are the role itself: "the VP's duties", "filled the director's shoes".
OWNS_ROLE = re.compile(rf"\s+(?:{'|'.join(sorted(TAKEN_ROLES))})\b", re.I)
# What may join two titles, so the second is read as the first is: "the VP and the CTO", "VP, CTO or COO", "directors, vice
# presidents and later the CTO", "at VP level, and later the CTO".
JOINED_TITLES = re.compile(r"\s*(?:,|,?\s*(?:and|or|nor|&))\s+(?:(?:the|a|an|their|its|his|her|our|your|my|\d+|two|"
                           r"three|four|five|several|many|some|various)\s+)?"
                           r"|(?:\s+(?:levels?|leadership)\b)?\s*,?\s*and\s+later\s+(?:the|its|our|their)\s+", re.I)


# "In the VP of Engineering role, I built ...": a role a clause says something was done in, in the past.
IN_ROLE = re.compile(r"(?:\x02|[,;:]\s*)in\s+(?:the|my|that|this)\s+\Z", re.I)
IN_ROLE_DONE = re.compile(r"\s+(?:role|position|job|post)\b(?:\s+(?:at|with|for)\s+[^,;.]{0,60}?)?\s*,\s*(?:(?-i:I)\s+)?"
                          rf"(?:[a-z]+ed|{'|'.join(sorted(IRREGULAR_VERBS))})\b", re.I)
# A verb after a title, past where it was, that makes it a clause about its holder: "The VP at Globex was my mentor".
FRAGMENT_VERB = re.compile(r"(?:\s+(?:title|role|position|job|post))?(?:\s+(?:at|of|on|from|in|for)\s+[^,.;:()]{0,40}?)?"
                           r"\s+(?:was|is|were|are|has|had|have|did|does|"
                           r"will|would|can|could|may|might|should|\w+ed)\b|\s+[a-z]+s\b|\s*,?\s*(?:who|whom|whose|that|which)\b",
                           re.I)
# A possessive right before a title, which makes it a person: "my manager", "your VP of Engineering".
POSSESSED = re.compile(rf"(?<!\bto\s)(?<!\bas\s)\b(?:my|our|your|his|her|their)(?:{_FREE})?\s+\Z", re.I)
# Being or becoming before that possessive, which makes it what the candidate was: "Became their CTO".
BEING_POSSESSED = re.compile(r"\b(?:was|were|is|are|am|be|been|being|became|become|becomes|remained|remain|stayed|"
                             r"named|made|promoted)\s+(?:not\s+|never\s+)?(?:my|our|your|his|her|their)\b[^,;:]*\Z", re.I)
# The candidate said to be the title, after it: "the VP of Engineering, was me", "duties were mine".
SAID_SELF = re.compile(r"(?:\s+(?:title|role|job|position|post|duties|seat|chair))?(?:\s+(?:at|of|on|for|in)\s+[^,.;:()]{0,40}?)?"
                       r"\s*(?:,[^,.;:]{0,40},)?\s+(?:also\s+|then\s+|later\s+|soon\s+)?(?:was|is|were|became|are|will\s+be|"
                       r"would\s+be|has\s+been|had\s+been)\s+(?:me|mine|myself)\b|\s+myself\b"
                       # "The VP of Engineering, that was me" (adv-plain).
                       r"|\s*(?:,|—|–|\s-|:)\s*(?:that|this|it|which)\s+(?:was|is|['’]s|would\s+be|has\s+been|had\s+been)\s+"
                       r"(?:me|mine|myself|yours\s+truly)\b", re.I)
# A title said to be a named person's: "was Dana Lee".
WAS_NAMED = re.compile(r"(?:\s+(?:at|of|on|for|in)\s+[^,.;:()]{0,40}?)?\s+(?:was|is|became|remains)\s+"
                       r"((?-i:[A-Z][a-z][\w'’-]*\s+([A-Z][\w'’-]+)))", re.I)
# The candidate said to hold it too: "and so did I", "as was I", "me included".
SELF_ALSO = re.compile(r"\b(?:and|or|nor|as|like|including|with)\s+(?:(?-i:I)|me|myself)\b|\b(?-i:I)\s+(?:was|did|too)\b|"
                      r"\b(?:did|was|were|am|had)\s+(?-i:I)\b|\b(?:after|before)\s+(?:me|myself|(?-i:I)\s+did)\b|"
                      r"\bme\s+(?:too|included|as\s+well)\b|\bwe\b", re.I)


def _set_off_after(after: str) -> bool:
    """Whether a title sets something off after it in its sentence, a bracket, a dash or a comma before anything but a
    past verb, as "The VP of Engineering (Dana Lee) approved" and "The VP, my mentor, approved" do, but not "Then the VP
    of Engineering, led 3 robot launches"."""
    sentence = re.split(r"[.;!?]", after, maxsplit=1)[0]
    if re.search(r"[(\[—–]|\s-\s", sentence):
        return True
    return any(not PAST_AFTER.match(sentence, comma.end()) for comma in re.finditer(",", sentence))


# A past verb, as a resume's bullet goes on with after a comma: "led", "shipped".
PAST_AFTER = re.compile(rf"\s*(?:[a-z]+ed|{'|'.join(sorted(IRREGULAR_VERBS))})\b", re.I)


def _did_something(after: str, at: int) -> bool:
    """Whether what DID finds at after[at:] is something someone did: not "was" or "named", unless it has an object, as
    "nominated me" has."""
    did = DID.match(after, at)
    if did is None:
        return False
    verb = did.group(1).lower()
    if verb in COPULAS:
        return False
    return verb not in SELF_VERBS or re.match(r"\s+(?:me|us|him|her|them|the|a|an|my|our)\b", after[did.end():], re.I) is not None


# Words a clause sets off inside it that say only when, for how long or how, taken out so that the clause reads as its
# claim does: "I was, in 2020, the VP" as "I was the VP", "I served (for three years) as VP" as "I served as VP"
# (adv-plain). A hedge, as "nearly" or "supposedly", isn't taken out, and neither is anything that names someone.
_HEDGES = r"hardly|barely|scarcely|nearly|almost|supposedly|allegedly|only|reportedly|apparently|seemingly"
SET_OFF_WHEN = re.compile(
    r"\s*(?:,|\(|—|–|\s-)\s*(?:(?:in|for|from|after|over|by|during|since|until|till|within|around|about|before|across|"
    r"throughout|following|as\s+of|at\s+(?:the\s+)?(?:time|age|start|end|outset))\b[^,;:()—–.!?\x02]{0,60}?|"
    rf"(?:(?!(?:{_HEDGES})\b)\w+ly|then|later|soon|again|eventually|once|twice|also|still|finally|first|next|"
    r"in\s+turn|in\s+time|in\s+the\s+end|at\s+last|at\s+first|after\s+that|over\s+time|by\s+then)"
    r")\s*(?:,|\)|—|–|\s-)(?=\s)", re.I)
# The subject and its verb opening the sentence, set off from the title by anything at all, as long as nothing but "as"
# or "to" and a determiner stands between the end of what's set off and the title: "I was, after nine years of
# building motor-control firmware, test benches and tools, the VP" (adv-plain).
_SET_OFF_SPAN = r"\s*(?:,|\(|—|–|\s-)[^;:.!?\x02]*(?:,|\)|—|–|\s-)\s*"
SET_OFF_CLAIM = re.compile(
    rf"\x02{_LEADING}{_SELF}{_AUX}(?:{_BEING}{_SET_OFF_SPAN}|\s+(?:served|worked|acted){_SET_OFF_SPAN}as\s+|"
    rf"(?:\s+(?:was|were|been|got|get))?\s+(?:promoted|elevated|advanced|moved\s+up|stepped\s+up|rose|risen|progressed)"
    rf"{_SET_OFF_SPAN}(?:to|into)\s+)(?:(?:the|a|an|our|their|its)\s+)?\Z", re.I)
# A title after one the same clause claims, joined by "then" or "later": "I was a lead, then VP", "I was software lead
# and later VP", "I was promoted to lead, then to VP" (adv-plain).
THEN_TOO = re.compile(
    rf"(?:{_SELF}{_AUX}(?:{_BEING}|(?:\s+(?:was|were|been|got|get){_AUX})?\s*{_MOVED})|\x02{_LEADING}(?:was|became|{_MOVED}))"
    # What it first claims names no one the later title could be said of: "I was a lead reporting to Dana Lee and later the
    # VP" says nothing of the VP.
    r"\s+(?:(?!\b(?:to|with|for|under|alongside|beside|by|from|towards?|reporting|supporting|assisting|advising|helping)\b)"
    r"[^,;:.!?()\x02]){1,60}?(?:\s*,\s*|\s+)(?:and\s+|but\s+)?(?:then|later|eventually|subsequently|finally|afterwards|"
    r"after\s+that|in\s+turn|ultimately)(?:\s*,)?\s+(?:to\s+|into\s+)?(?:(?:a|an|the|our|their)\s+)?\Z", re.I)
# The title said to be the candidate's after it: "VP of Engineering is my title", "... was my role at Globex" (adv-plain).
MY_TITLE_AFTER = re.compile(r"(?:\s+(?:at|for|with|in)\s+[^,;:()]{1,60}?)?\s+(?:is|was|became|has\s+been|had\s+been|remains|"
                            r"remained)\s+(?:(?:also|then|once|now|still|officially|formally|briefly)\s+)?(?:my|our)\s+"
                            r"(?:(?:official|job|current|former|last|first|old|actual|real|own)\s+)?(?:title|role|job|position|"
                            r"post|rank|designation)\b", re.I)
# A sentence that opens with serving or working as the title, and goes on to what it did for the candidate: "Serving
# as VP taught me budgets", "Becoming VP, I learned ...", or with something done as it, "Reporting to the CEO as VP,
# I ran the team" (adv-plain). "Working as a VP requires stamina" says nothing of the candidate.
GERUND_OPENING = re.compile(rf"\x02{_LEADING}(?:serving|working|acting|becoming|having\s+(?:been|become|served|worked|acted))"
                            rf"(?:\s+as)?{_GAP}\Z", re.I)
GERUND_AS = re.compile(rf"\x02{_LEADING}[a-z]+ing\b[^,;:()\x02]{{0,80}}?(?<!\bsuch)(?<!\bwell)(?<!\bsame)\s+as{_GAP}\Z", re.I)
GERUND_BORNE_OUT = re.compile(r"(?:\s+(?:at|for|with|in|on|of|from|during|since|until|over|across)\b[^,;.]{0,80}?)?"
                              rf"(?:\s*,\s*(?:(?-i:I)\b|we\b|[a-z]+ed\b|(?:{'|'.join(sorted(IRREGULAR_VERBS))})\b)|"
                              r"\s+(?:[a-z]+ed|taught|gave|showed|made|left|took|brought|got|meant|let|kept|put|built|won|led)\s+"
                              r"(?:me|us|my|our)\b)", re.I)
# "I made VP", "I made director", "I reached VP": a rank reached, with no "the" or "a" that would make it a person.
MADE_RANK = re.compile(rf"{_SELF}{_AUX}\s+(?:made|make|makes|making|reached|reach|reaching|attained|attain|achieved|"
                       r"made\s+it\s+to|got\s+to)\s+\Z", re.I)
# A line that labels the title as the candidate's: "- Title: VP of Engineering", "Role: VP", "Experience: VP".
LABEL_FRAME = re.compile(r"\x02(?:(?:my|current|job|official|last|previous|most\s+recent)\s+)?(?:title|role|position|post|"
                         r"rank|designation|job\s+title|experience|grade)\s*(?::|—|–|\s-|=)\s*(?:(?:a|an|the)\s+)?\Z", re.I)
# After a denial, words that say the title was held at some other time or place: "I haven't been VP since 2022", "I
# wasn't VP until 2021", "I'm not VP anymore", "I wasn't VP at Northbridge, but at Globex", "I wasn't VP in 2019, but I
# was in 2021" (adv-plain). "I wasn't a director, but I was a lead" says nothing of the director, and neither does "...,
# but at Lakeshore Instruments I was an engineer".
DENIAL_HELD = re.compile(r"\b(?:since|until|till|anymore|any\s+more|again|no\s+longer)\b|,?\s*\bbut\s+(?:"
                         r"(?:at|with)\s+(?-i:[A-Z])[\w&'’.-]*(?:\s+(?-i:[A-Z])[\w&'’.-]*)*\s*(?:[.,;!?)]|$)|"
                         r"(?:(?-i:I)|we)\s+(?:was|were|am|did|became|have\s+been|had\s+been)(?=\s*(?:[.,;!?)]|$|"
                         r"(?:in|at|by|from|for|later|then|eventually|afterwards|once|briefly)\b|(?:19|20)\d\d))|"
                         r"in\s+practice|in\s+effect)", re.I)
# After a title someone else is said to hold, words that say the candidate held it too: "My manager became VP, and so
# did I", "Dana Lee became VP after me", "..., as did I" (adv-plain).
SELF_TOO_AFTER = re.compile(r"[^.;!?]*?(?:,\s*|\s+)(?:and\s+so\s+(?:did|was|were|have|had|am|do)\s+(?:(?-i:I)|we)|as\s+(?:did|was|"
                            r"were|have|had|do)\s+(?:(?-i:I)|we)|and\s+(?:(?-i:I)|we)\s+(?:did|was|were|am)\s+too|(?:and\s+)?"
                            r"(?:me|myself)\s+too|(?:after|before|succeeding|replacing|following)\s+(?:me|myself)|"
                            r"like\s+(?:me|myself)(?=\s*(?:[.,;!?)]|$))|(?:after|before)\s+(?:(?-i:I)|we)\s+did)\b", re.I)
# After a title naming several people, words that put the candidate among them: "Directors such as myself", "The
# directors, myself included,", "Staff Engineers like me use the bench" (adv-plain), though not "Directors like me."
PLURAL_SELF = re.compile(r"(?:\s+(?:at|of|in|for|on|across)\s+[^,;:()]{1,60}?)?\s*,?\s*(?:(?:such\s+as|including|among\s+"
                         r"(?:them|whom)|amongst\s+them)\s+(?:me|myself)\b|(?:me|myself)\s+included\b|like\s+(?:me|myself)"
                         r"(?=\s+(?:also\s+|all\s+|often\s+|usually\s+)?(?!(?:to|a|an|the|very|so|too|more|much|because|and|"
                         r"but|for|at|in|on|as|when|if|or|now|then|well|personally|\w+ly)\b)[a-z]+))", re.I)
# A title whose own last word says it's the role: "took the VP of Engineering job".
ROLE_IN_PHRASE = re.compile(r"\s(?:role|title|position|job|post|seat|rank)$", re.I)


TRAILING_TITLE = re.compile(rf"\x02(?:[a-z]+ed|{'|'.join(sorted(IRREGULAR_VERBS))})\b[^;()—–\x02]{{0,160}}?(\S+)\s*"
                            r"(?:,|;|\(|—|–|\s-)\s*(?:as\s+)?(?:the\s+)?\Z", re.I)


def _trailing_title(before: str, after: str) -> bool:
    """Whether a title ends a resume line that opens with what was done, set off after it as the role it was done in:
    "- Led 3 robot launches, VP of Engineering", "...; VP", "... (VP)" (adv-plain). One set off after a person, a name
    or another title is theirs: "- Briefed Dana Lee, VP of Engineering", "- Reported to the CTO (VP)"."""
    found = TRAILING_TITLE.fullmatch(before)
    if found is None or not re.fullmatch(r"\s*\)?\s*[.;]?\s*", after):
        return False
    word = found.group(1)
    bare = _bare(word)
    return (word[:1].islower() and not _possessive(word) and not _role_word(word)
            and bare not in PERSON_NOUNS | PEOPLE and bare.rstrip("s") not in PERSON_NOUNS | PEOPLE)


def _verb_follows(after: str) -> bool:
    """Whether what follows a title makes the words before it the subject of a verb of their own, past where it was or
    past a clause set off after it: "The person who was VP of Engineering approved", "The CTO, who was VP of
    Engineering before, hired me"."""
    return bool(DID.match(after) or FRAGMENT_VERB.match(after) or re.match(
        rf"[^,.;:!?]*,\s*(?:[a-z]+ed|{'|'.join(sorted(IRREGULAR_VERBS | FINITE_VERBS))})\b", after, re.I))


# A title named as a goal, which claims nothing (#473): after a wish and "to become", "to be", "to grow into", "to make"
# or the like, as in "I hope to become a director", "My goal is to become a VP of Engineering", "I'm excited to grow
# into a director role", "I want to make VP"; after "My goal is", "My target role is" or "My next role should be"; or
# before "is my goal", as in "Becoming VP of Engineering is my goal". Not after "remain" or "keep", which say it's held.
_WISHES = (r"(?:hope[sd]?|hoping|aim(?:s|ed|ing)?|aspir(?:e[sd]?|ing)|want(?:s|ed|ing)?|wish(?:es|ed|ing)?|plan(?:s|ned|ning)?"
           r"|intend(?:s|ed|ing)?|dream(?:s|ed|ing)?|goals?|ambitions?|aspirations?|targets?|objectives?|eager|excited|keen"
           r"|ready|working|striv(?:e|es|ing)|looking|like|love|prepar(?:e[sd]?|ing)|track|step|seek(?:s|ing)?|motivated"
           r"|determined|committed)")
_TO_BECOME = (r"(?:be|become|becoming|grow(?:ing)?\s+into|step(?:ping)?\s+(?:up\s+)?(?:into|to)|mov(?:e|ing)\s+(?:up\s+)?(?:into|to)"
             r"|reach(?:ing)?|mak(?:e|ing)|hold(?:ing)?(?:\s+the\s+(?:title|role|position)(?:\s+of)?)?|serv(?:e|ing)\s+as"
             r"|work(?:ing)?\s+as|land(?:ing)?|earn(?:ing)?(?:\s+the\s+(?:title|role)(?:\s+of)?)?"
             r"|tak(?:e|ing)\s+on(?:\s+the\s+(?:title|role)\s+of)?|ris(?:e|ing)\s+to|progress(?:ing)?\s+to|advanc(?:e|ing)\s+to"
             r"|(?:be|being|get|getting)\s+promoted\s+to)")
GOAL_BEFORE = re.compile(
    rf"\b{_WISHES}(?:\s+(?!(?:(?-i:I)|and|but|so|then)\b)[\w'’-]+){{0,4}}?\s+(?:to|of|toward|towards)\s+"
    r"(?:(?:one\s+day|someday|eventually|soon|ultimately|then"
    rf"|also|really|finally|quickly|in\s+time)\s+)?{_TO_BECOME}\s+(?:(?:a|an|the|my|our|your|their)\s+)?\Z"
    r"|\b(?:my|our)\s+(?:(?:real|long-term|ultimate|main|next|career|stated|personal)\s+)?(?:goal|aim|ambition|aspiration"
    r"|dream|target|objective|plan|hope)\s+(?:is|was|would\s+be|will\s+be|remains)\s+(?:(?:a|an|the)\s+)?\Z"
    r"|\b(?:my|our)\s+(?:goal|target|dream|ideal|desired|preferred|intended|aspirational|hoped-for|wished-for)\s+(?:role|job"
    r"|title|position|post|step|move)\s+(?:is|was|would\s+be|will\s+be|should\s+be|might\s+be|could\s+be|remains)\s+"
    r"(?:(?:a|an|the)\s+)?\Z"
    r"|\b(?:my|our)\s+(?:next|future|eventual)\s+(?:role|job|title|position|post|step|move)\s+(?:is|would\s+be|will\s+be"
    r"|should\s+be|might\s+be|could\s+be)\s+(?:(?:a|an|the)\s+)?\Z"
    r"|(?:\x02|[,;]\s*)(?:next\s+(?:role|step)|goal|objective|target(?:\s+role)?|aim|ambition|career\s+goal)\s*[:—–-]\s*\Z",
    re.I)
GOAL_AFTER = re.compile(
    r"\s+(?:(?:role|title|position|job)\s+)?(?:is|was|remains|would\s+be|will\s+be|has\s+been|had\s+been|felt\s+like"
    r"|seemed|seems|looks\s+like)\s+(?:(?:a|an|the|my|our)\s+)?(?:(?:real|long-term|longer-term|ultimate|eventual|next|big"
    r"|clear|personal|career|stated|main|natural|logical|obvious|huge)\s+)*(?:goal|aim|ambition|aspiration|dream|target"
    r"|objective|next\s+step|stretch|reach|long\s+shot|hope|plan)\b", re.I)
# What says, later in its sentence, that a goal was met or a title held before all the same: "My goal was VP, and I
# reached it", "I hope to become VP again", "I'd like to become VP, as I was at Globex" (#473).
GOAL_MET = re.compile(
    r"\b(?:reached|achieved|attained|met|hit|made|got|landed|realized|realised|fulfilled|became|become|earned|won|secured"
    r"|took|taken|did)\s+(?:it|that|this|there|one|so|the\s+(?:title|role|job|post|position))\b"
    r"|\b(?-i:I)\s+(?:did|have|had)(?:\s+(?:so|too|since|already|by\s+(?:19|20)\d\d))?\s*(?:[.;,!?)]|$)"
    r"|\b(?:since|until|till)\s+(?:19|20)\d\d\b|\bagain\b|\bonce\s+more\b|\bany\s*more\b|\bno\s+longer\b"
    r"|\b(?:as|like)\s+(?:(?-i:I)|it)\s+(?:was|did|have|had)\b|\b(?:a|the)\s+(?:title|role|position|job)\s+(?-i:I)\s+(?:held|had|hold"
    r"|have\s+held)\b|\b(?:which|that|who)\s+(?-i:I)\s+(?:(?:have|had|already|once|previously|also|then)\s+)*(?:held|had|hold"
    r"|did|been|became|was(?!\s+(?:\w+ing|about|not|never|told|asked)\b))\b|\bhaving\s+(?:been|held|served|had|worked)\b",
    re.I)
# A plain lack of a title, with no negative before it: "I lack a nurse manager title", "Without a director title, I
# led ..." (#473). "I never lacked a director title" says the opposite.
LACKED_TITLE = re.compile(r"\b(?:lack(?:s|ed|ing)?|without)\s+(?:(?:a|an|the|any|formal|official|my|our)\s+){0,2}\Z", re.I)
# "As the VP of Engineering asked, I ...": "as" before a title someone else holds, and what they said or wanted after
# it (#473). "As a director based in Madison, I ..." and "As the VP of Engineering, I ..." say what you were.
AS_SOMEONE = re.compile(r"(?:\x02|[,;:—–(]\s*|\b(?:and|but|so|just|exactly)\s+)as\s+(?:the|our|your|their|my|his|her"
                        r"|[\w-]+['’]s)\s+(?:[a-z][\w'’-]*\s+){0,2}\Z", re.I)
AS_SOMEONE_DID = re.compile(
    r"\s+(?:(?:had|has|did|once|always|often|later|then|rightly|kindly|repeatedly)\s+)?(?:asked|asks|said|says|requested"
    r"|requests|suggested|suggests|noted|notes|put\s+it|puts\s+it|wanted|wants|expected|expects|predicted|predicts|feared"
    r"|fears|hoped|hopes|promised|promises|explained|explains|pointed\s+out|recommended|recommends|advised|advises"
    r"|instructed|directed|planned|plans|intended|intends|insisted|insists|demanded|demands|warned|warns|reminded|reminds"
    r"|told|tells|liked\s+to\s+say|likes\s+to\s+say|would\s+say|wrote|writes|described|describes|mentioned|mentions"
    r"|announced|announces|confirmed|confirms|agreed|agrees|decided|decides|proposed|proposes|required|requires|needed"
    r"|needs|urged|urges)\b", re.I)
# Or the subject of a clause about something else, after "that", "which" or "whom" or right after what it's about: "the
# bench that the VP of Engineering approved", "the person the CTO called", "the dashboards that 40 ward managers check",
# with a verb after it (#473). Not the role it held: "the role that the VP of Engineering held".
RELATIVE_SUBJECT = re.compile(rf"(?:\b(?:that|which|whom)|\b(?:the|a|an|every|each|any)\s+(?:[a-z][\w'’-]*\s+){{0,2}}?"
                              rf"(?!(?:that|which|whom|who)\b)[a-z][\w'’-]*)\s+(?:{_PEOPLE_DET}){_FREE}\s+\Z", re.I)
RELATIVE_VERB = re.compile(
    r"\s+(?:(?:also|still|all|now|often|each|always|then|later|really|actually|personally|regularly|daily|usually|first"
    r"|once|had|have|has|would|will|could|can|may|might|should|must|did|do|does)\s+){0,2}"
    r"(?:(?:is|was|were|are|had\s+been|has\s+been)\s+(?:[a-z]+(?:ing|ed)|being|out|away)\b"
    r"|(?!(?:and|or|but|nor|of|in|at|on|for|with|to|from|by|as|who|whom|that|which|than|like|role|title|job|position|post"
    r"|seat|rank|level|duties|experience|years|days|tenure|is|was|were|are|am|be|been|became|become|remained|held|had"
    r"|vacated|left|occupied|filled|used\s+to|once|himself|herself|themselves|me|myself)\b)[a-z]+\b)", re.I)
# Someone else doing something right now, after a title DOER finds: "when the VP of Engineering was hiring" (#473).
PROGRESSIVE = re.compile(r"\s+(?:was|is|were|are)\s+(?:still\s+|busy\s+|then\s+|also\s+)?(?!going\s+to\s+be\b)[a-z]+ing\b",
                         re.I)


@functools.cache
def _other_subject_long() -> re.Pattern[str]:
    """Someone else, in more words than OTHER_SUBJECT reads, or after a place or a time opening the sentence, said to
    hold a title, compiled once PERSON_NOUNS, below, is: "My skip-level manager was the VP of Engineering", "At Globex
    Automation my manager was the VP of Engineering", "In 2019 my manager was ..." (#473)."""
    people = "|".join(sorted(PERSON_NOUNS - {"predecessor"}))
    return re.compile(r"(?:\x02|[,;:]\s*|\b(?:and|but)\s+|\x02(?:at|in|on|during|with|for|from|by|back\s+at|back\s+in|early"
                      r"\s+on|later|then)\b[^,;:]{0,60}?\s+)(?:my|our|his|her|their|your)\s+(?:[\w'’-]+\s+){0,2}"
                      rf"(?:{people})" + _SAID_TO_BE, re.I)


def _who_reading(before: str, after: str, answer: str, own: frozenset[str]) -> str | None:
    """Whose a title after "who was" is, from whom "who" is said of (adv-who): CLAIMED for the candidate, as in "I am an
    engineer who was ...", "Alex Rivera, who was ...", "I, who was ...", a line that opens "Firmware engineer who became
    ...", or a question that `answer`, the next sentence, answers "Me."; OTHERS_TITLE for someone plainly else, as in
    "my mentor, who was ...", "Dana Lee, who was ...", "I mentored an engineer who became ...", "The person who was ...
    approved"; UNSURE for anyone else; None when "who was" doesn't come right before the title."""
    who = WHO_WAS.search(before)
    if who is None:
        return None
    phrase = before[:who.start()].rstrip().rstrip(",").rstrip()
    if re.fullmatch(r"\x02?\s*(?:(?:so|and|but|then|now|guess)\s*,?\s*)?", phrase, re.I):
        if answer and SELF_ANSWER.match(answer):
            return CLAIMED  # "Who was the VP? Me."
        other = re.match(r"\s*((?-i:[A-Z][\w'’.-]*)(?:\s+(?-i:[A-Z][\w'’.-]*)){0,3})\s*[.!]", answer)
        return OTHERS_TITLE if other and not _own_name(other.group(1), own) else UNSURE  # "... ? Dana Lee."
    if re.search(r"(?:^|[\s\x02(])(?:(?-i:I)|me|myself)\Z", phrase, re.I):
        return CLAIMED
    named = re.search(r"(?:^|[\s\x02(])((?-i:[A-Z][\w'’.-]*)(?:\s+(?-i:[A-Z][\w'’.-]*)){0,3})\Z", phrase)
    if named and not any(_role_word(word) for word in named.group(1).split()):
        words = [_bare(word) for word in named.group(1).split()]
        mine = all(word in own for word in words) and words[-1] not in ORGANIZATION_WORDS
        return CLAIMED if mine else OTHERS_TITLE
    if re.search(r"(?:\b(?:my|our|your|his|her|their|its)|['’]s?)\s+(?:[\w'’-]+\s+){0,2}[\w'’-]+\Z", phrase, re.I):
        return OTHERS_TITLE  # "my mentor, who was", "Dana's manager, who was".
    # The noun phrase "who" follows: up to five words back, none a preposition, a pronoun or a verb's participle, and
    # the determiner before them.
    opened = phrase.startswith("\x02")
    tokens = phrase.lstrip("\x02").split()
    k = len(tokens)
    while (k and len(tokens) - k < 5 and not re.search(r"[,;:()]$", tokens[k - 1]) and _bare(tokens[k - 1]) not in WHO_STOPS | FINITE_VERBS | SELF_WORDS
           and not (_bare(tokens[k - 1]).endswith("ed") and _bare(tokens[k - 1]) not in DESCRIPTORS | ED_WORDS)):
        k -= 1
    if k and _bare(tokens[k - 1]) in ("a", "an", "the"):
        k -= 1
        if k > 1 and [_bare(word) for word in tokens[k - 2:k]] == ["one", "of"]:
            k -= 2
    words, head = tokens[k:], " ".join(tokens[:k])
    if words:
        if re.search(rf"{_SELF}{_AUX}{_BEING}\Z", head, re.I):
            return CLAIMED  # "I am an engineer who was", "I'm someone who was".
        if re.search(r"(?:^|[,;:—–(]|\b(?:and|but|so|now))\s*as\Z", head, re.I) and (opened or head.lower() != "as") \
                and re.match(r"[^,;:.!?]*,\s*(?:(?-i:I)|we|my|our)\b", after, re.I):
            return CLAIMED  # "As the person who was Director of Firmware, I approved".
        if re.search(r"\byou(?:['’]ll|\s+will|['’]d|\s+would)\s+(?:find|get|gain|have|hire|be\s+(?:hiring|getting))"
                     r"(?:\s+in\s+me)?\Z|\b(?:in|with)\s+me,?\s+you\s+(?:get|have|find|gain)\Z", head, re.I):
            return CLAIMED  # "You'll find a candidate who was ...", "In me, you get an engineer who was ...".
        first = _bare(words[0])
        if opened and not head and first not in ("the", "one", "someone", "somebody") and not (
                first in IRREGULAR_VERBS or _verb_like(first) or first.endswith("ing")):
            if not _plural(words[-1]) and not _verb_follows(after):
                # A line that opens with what you are: "Firmware engineer who became Staff Engineer in 2023".
                relation = _bare(words[-1]) in PERSON_NOUNS - PEOPLE - {"manager", "lead", "founder", "partner"}
                return OTHERS_TITLE if relation else CLAIMED
        elif head and not re.search(r"\byou(?:['’](?:ll|d|re))?\b", head, re.I):
            return OTHERS_TITLE  # "I mentored an engineer who became", "worked with an engineer who was".
    return OTHERS_TITLE if _verb_follows(after) else UNSURE


# Words for a time that may open a clause pointing back to a title, before "I": "...; eventually I held that title",
# "... . By 2022 that title was mine" (#477).
_LATER_OPENER = (r"(?:(?:later|then|eventually|soon|afterwards?|subsequently|ultimately|in\s+time|in\s+the\s+end"
                 r"|in\s+(?:19|20)\d\d|by\s+(?:19|20)\d\d|(?:a|one|two|three|four|five|six|\d+)\s+(?:years?|months?)\s+later"
                 r"|(?:soon|shortly)\s+after(?:wards?)?)\s*,?\s+)")
# Where a later clause of a title's sentence opens: a comma, a semicolon, a colon, a dash, or "and", "but" or "so".
_LATER_CLAUSE = rf"(?:[,;:—–]|\s-{{1,2}}\s|\s+(?=(?:and|but|so)\s))\s*(?:(?:and|but|so)\s+)?{_LATER_OPENER}?"
_ROLE_POINTED = r"(?:that|this|the\s+same)\s+(?:very\s+)?(?:same\s+)?(?:title|role|position|job|post|rank|seat|chair)\b"
# How long a title pointed back to was held, after "for": "...; I held that title for 3 years", "... for a while" (#477).
# Any other "for", "as" or "of" may say what else it was: "I had that job for her", "the same role as before", and "that
# job for a week" may be a task.
_HELD_FOR = (r"(?:(?:about|almost|nearly|over|around|roughly|more\s+than|less\s+than|just|only|another|close\s+to|well\s+over)"
             r"\s+)?(?:(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|many|some|a\s+few"
             r"|a\s+couple\s+of|the\s+(?:next|last|past|first|following|better\s+part\s+of))\s+(?:[\w-]+\s+)?(?:years?|months?"
             r"|weeks?|days?|decades?|quarters?|terms?|seasons?|stints?)|years|months|decades|ages|a\s+(?:while|time|spell|bit)"
             r"|long|good)\b")
# What says plainly that the candidate held a title pointed back to: "I held that title", "that title was mine", "it was
# me", "that person was me" (adv-next). Not "I had that title in mind" (#477).
_SELF_CLAIM = (
    r"(?:(?-i:I|we)(?:\s+(?:also|later|then|once|eventually|soon|briefly|since|still|now|proudly|"
    r"officially|ultimately|subsequently|too))?(?:\s+(?:have|had)|['’]ve)?(?:\s+(?:also|later|then|once|eventually|soon|"
    rf"since|still|now))?\s+(?:held|hold|had|have|kept|bore|carried|wore|occupied)\s+{_ROLE_POINTED}"
    rf"(?!\s+(?:of|as(?!\s+(?:well|of)\b)|for(?!\s+{_HELD_FOR})|in\s+(?:mind|my\s+sights|view)|on\s+my\s+(?:radar|list|roadmap))\b)"
    r"(?!(?<=\bjob)\s+for\b)"
    rf"|{_ROLE_POINTED}\s+(?:was|is|became|has\s+been|had\s+been)\s+(?:(?:all|later|also|then|once|briefly)\s+)?"
    r"(?:mine|my\s+own)\b"
    r"|(?P<person>it|that|this|(?:that|the)\s+(?:person|one|holder|individual|man|woman))\s+(?:was|is|['’]s|has\s+been|"
    r"had\s+been)\s+(?:me|myself|yours\s+truly)(?=\s*(?:$|[.,;:!?)\]—–]|\s-|\s+(?:too|then|again|all\s+along)\b)))")
# A later clause of a title's sentence that says so: "The VP of Engineering approved the plan; I held that title", ",
# and that title was mine", "...; it was me", "..., and that person was me" (adv-next).
SELF_LATER = re.compile(rf"{_LATER_CLAUSE}{_SELF_CLAIM}", re.I)
# Or the next sentence, opening with it, after a time it may give: "The VP of Engineering approved the plan. I held that
# title later.", "... . Later I held that title myself.", "... . By 2022 that title was mine." (#477)
SELF_NEXT_SENTENCE = re.compile(rf"(?P<opener>{_LATER_OPENER}?){_SELF_CLAIM}", re.I)
# A later clause of its sentence that may say the candidate took it over from its holder, so it isn't plainly theirs
# but isn't plainly someone else's either: "The VP of Engineering approved the plan; I was her successor", "...; I
# replaced her" (adv-next).
TAKEN_LATER = re.compile(
    rf"{_LATER_CLAUSE}(?-i:I)(?:['’]m|['’]ve\s+been|\s+(?:(?!never\b|not\b)\w+\s+)?(?:am|was|became|had\s+become|"
    r"have\s+been))\s+(?:(?:named|made|appointed|chosen|picked|tapped|formally|officially)\s+)?(?:her|his|their|its)\s+"
    r"(?:(?:eventual|direct|immediate|permanent)\s+)?(?:successor|replacement)\b"
    r"|(?-i:I)\s+(?:(?!never\b|not\b)\w+\s+)?(?:succeeded|replaced|relieved)\s+(?:her|him|them)\b(?!\s+(?:with|as)\b)", re.I)
# Words after a title that give its job to the candidate: "The VP of Engineering job went to me" (adv-next).
JOB_TO_ME = re.compile(r"\s+(?:role|job|post|position|title|seat)\s+(?:(?:went|fell|passed|was\s+(?:given|handed|awarded|"
                       r"passed))\s+(?:on\s+)?to\s+me|(?:became|was|is)\s+(?:all\s+)?mine)\b", re.I)
# A relative clause right after a title that says the candidate held it, which a later clause pointing back does too:
# ", a title I held later", ", which I became in 2021", ", the role I took over when she left", ", as I was later" (#477).
# What follows the verb ends the clause or says where or when, so "which I was glad to do", "which I was later offered"
# and "which I was after" say nothing of it, and "which I did" may mean what the clause before says.
_HELD_TRAILING = (r"(?:\s+(?:later|then|once|also|briefly|eventually|afterwards?|myself|too|again|only|since|subsequently"
                  r"|now|today|currently|still|as\s+well))*")
_HELD_ENDS = (r"(?=\s*(?:[.,;:!?)\]—–]|$)|\s+(?:(?:for|until|till|from|before|since|during|over|there|here|when)\b"
               r"|in\s+(?:19|20)\d\d\b|at\s+(?!(?:the\s+(?:time|start|outset|moment)|first|times|least|once|heart"
               r"|that\s+point)\b)|with\s+(?-i:[A-Z])|after\s+(?!all\b)))")
_HELD_ADVERBS = (r"(?:(?:later|also|then|once|eventually|soon|briefly|since|still|now|subsequently|ultimately|previously"
                 r"|already|myself|too|long|proudly|officially|formally)\s+)*")
HELD_RELATIVE = re.compile(
    r"(?:\s+(?:title|role|position|job|post)\s*,?|\s*(?:,|\(|—|–|\s-{1,2}))\s*"
    r"(?:(?:(?:a|an|the)\s+(?:same\s+|very\s+)?(?:title|role|position|job|post|rank|seat)\s+(?:(?:that|which)\s+)?"
    rf"|(?:which|that)\s+)(?-i:I)(?:['’]ve|\s+have|\s+had)?\s+{_HELD_ADVERBS}(?:(?:held|hold|had|have|became|become"
    rf"|(?:took|taken)\s+(?:over|on)|assumed|inherited|filled|occupied|stepped\s+into|earned|landed|won|got){_HELD_TRAILING}"
    rf"|(?:was|been){_HELD_TRAILING}(?!\s+(?:after|with)\b)){_HELD_ENDS}"
    rf"|as\s+(?-i:I)(?:['’]ve|\s+have|\s+had)?\s+{_HELD_ADVERBS}(?:was|became|become|been){_HELD_TRAILING}"
    r"(?=\s*(?:[.,;:!?)\]—–]|$)))", re.I)
# Someone besides a title's holder whom a later "it was me" may point back to: "The VP asked for a volunteer; it was
# me", "The VP asked who had shipped it; it was me" (adv-next).
OTHER_ANTECEDENTS = {"someone", "somebody", "anyone", "anybody", "everyone", "whoever", "who", "whom", "one", "volunteer",
                     "candidate", "winner", "pick", "choice", "nominee", "owner", "author", "her", "him", "them", "you",
                     "us", "she", "he", "they"}


def _pointed_back(text: str, end: int, low: int, high: int) -> tuple[int, str, bool] | None:
    """Where a later clause of the sentence at text[low:high] says plainly that the candidate held the title ending at
    `end`, or the next sentence opens by saying so, as (where it starts, the words between, whether it points to a person
    as "it was me" does), or None: "The VP of Engineering approved the plan; I held that title", "... . Later I held that
    title myself." (adv-next, #477)."""
    after = text[end:min(high, end + FRAME_CHARS)]
    later = SELF_LATER.search(after)
    if later:
        return end + later.start(), after[:later.start()], later.group("person") is not None
    if high - end <= FRAME_CHARS and re.search(r"[.!?][\"'”’)\]]*\s+\Z", text[low:high]):
        following = SELF_NEXT_SENTENCE.match(text, high, high + FRAME_CHARS)
        if following:
            return high, text[end:high] + following.group("opener"), following.group("person") is not None
    return None


# Words with a pointer back to a title that say it came to the candidate after the title the line first gives them, or
# after someone else held it: "...; later I held that title myself", "...; I held that title too" (#477).
POINTED_LATER = re.compile(r"\b(?:too|also|as\s+well|myself|later|eventually|then|since|subsequently|ultimately|soon"
                           r"|afterwards?|next|in\s+(?:turn|time|the\s+end)|one\s+day|after\s+(?:her|him|them))\b", re.I)


def _someone_between(words: str, person: bool) -> bool:
    """Whether the words between a title and a later clause that points back to it name another title, which "that
    title" may as well point to, or, for a `person` pointed to by "it was me", anyone else that may be: "The VP and the
    CTO approved; I held that title", "The VP asked for a volunteer; it was me" (adv-next)."""
    for token in words.split():
        word = _bare(token)
        if _role_word(token) or (person and (word in OTHER_ANTECEDENTS or word.removesuffix("s") in PERSON_NOUNS)):
            return True
    return False


# A level an update was given at or to, whose title is the audience's: "Reported project status at director and VP level",
# "phase-gate reviews at VP level", "briefed leadership at director and VP level". The update has to be said, since "worked
# at VP level" and "led programs at VP level" may be the candidate's own (_level_told).
# Verbs of giving an update, as a line about yourself has them. "Present role" and "a brief stint" aren't among them.
_UPDATE_VERB = (r"(?:(?:report|present|communicat|escalat|brief|updat)(?:ed|ing|ting)|gave|giving|sent|sending|took|taking|carried|carrying|"
                r"(?<=\bI\s)(?:report|present|communicate|give|send|take)|(?<=\bwe\s)(?:report|present|communicate|give|send|take))")
# What's given. A bare "reports" may be people, and "status" may be a rank, so each needs the verb above, or what comes here.
_UPDATES = (r"(?:updates?|status(?:es)?|(?:status|executive|regular|program|project|leadership)\s+reporting|communications?|reports|"
            r"escalations|proposals|briefings?|presentations?|(?:gate|launch|program|project|status|business)\s+reviews|audiences?)")
_OFTEN_TOLD = r"(?:\s+(?:\w+ly|every\s+\w+|each\s+\w+|on\s+a\s+\w+\s+(?:cadence|basis)))?"
# The levels named before this one: "at director and VP level", "to director, VP and later CTO level".
_LEVELS_BEFORE = r"(?:\s+(?:the|an?|senior|executive|both))?(?:\s+[\w]+(?:\s*,|\s+(?:and|or|&)|\s*,\s*(?:and|or))(?:\s+(?:later|then|even|senior))?){0,3}\s+"
_NO_VERB = (r"(?!(?:while|when|whilst|as|then|who|where|after|before|my|to|until|since|became|become|was|am|is|were)\b)"
            r"(?!(?!reporting\b)[a-z]{2,}(?:ed|ing)\b)" + "".join(f"(?!{word}\\b)" for word in sorted(IRREGULAR_VERBS)) + r"[\w'’&]+")
LEVEL_TOLD = re.compile(
    # "Reported project status at", "gave updates to": the verb, then what was given. A person told isn't it: "briefed the CEO at".
    rf"(?:\b{_UPDATE_VERB}(?:,?\s+{_NO_VERB}){{0,16}}?\s+{_UPDATES}(?:,?\s+{_NO_VERB}){{0,16}}?\s+(?:at|to)|"
    rf"\b(?:report|communicat|escalat)(?:ed|ing)(?!\s+\w+ly\s+(?:at|to)\b)(?:,?\s+{_NO_VERB}){{1,16}}?\s+(?:at|to)|"
    # "Status reporting at", "an audience at", "with regular updates at", "phase-gate reviews with", "proposals taken to".
    rf"\b(?:(?:status|executive|regular|program|project)\s+reporting|audiences?){_OFTEN_TOLD}\s+(?:at|to|for)|"
    rf"\b(?:with|through)\s+(?:[\w-]+\s+){{0,3}}(?:updates|reviews|briefings){_OFTEN_TOLD}\s+(?:at|to|for|with)|"
    rf"\breviews{_OFTEN_TOLD}\s+with|"
    rf"\b{_UPDATES}\s+(?:taken|given|presented|sent)\s+to|"
    # Leadership at that level, told or present: "briefed leadership at", "reported status to leadership at".
    r"\b(?:briefed|briefing|kept|keeping|updated|updating|informed|informing|in\s+front\s+of)\s+(?:senior\s+|company\s+|the\s+|our\s+)?leadership\s+at|"
    rf"\b{_UPDATE_VERB}(?:,?\s+{_NO_VERB}){{0,16}}?\s+(?:to|for)\s+(?:senior\s+|company\s+|the\s+|our\s+)?leadership\s+at|"
    rf"\b(?:briefed|briefing|informed|informing|(?P<then>gave|giving|kept|keeping|updated|updating))){_LEVELS_BEFORE}\Z", re.I)
# After "gave" or "kept" and the level, what it was given or kept: "gave VP leadership regular updates", "kept ... informed".
_KEPT_TOLD = re.compile(r"[^.;:]{0,80}\b(?:updates?|briefings?|status|informed|updated|posted|current|up\s+to\s+date)\b", re.I)
# People an update was given to, named in a list: "reported to directors, vice presidents and later the CTO".
TOLD_SEVERAL = re.compile(rf"\b(?:{_UPDATES}|{_UPDATE_VERB}(?:,?\s+{_NO_VERB}){{0,16}}?)\s+to\s+(?:senior\s+)?(?:directors|managers|executives|leaders)\s*"
                          r"(?:,|,?\s*and)\s+(?:senior\s+)?\Z", re.I)
# What makes it a level: "VP level", "VP and C-level", "VP and later CTO level", "VP leadership". Not "VP level leader".
LEVEL_NEXT = re.compile(r"(?:\s*(?:,|,?\s*(?:and|or|&))\s+(?:(?:later|then|even|senior)\s+)?\w+){0,2}\s+"
                        r"(?:levels?|leadership|audiences?)\b(?!\s+(?:lead|leader|manager|role|title|position|job|post|employee|hire|responsib\w*)\b)", re.I)


# Words shortly before the update that make the level one the candidate rose to.
_ROSE = re.compile(r"\b(?:promoted|elevated|advanced|moved|rose|risen|progressed|climbed|appointed|transitioned|stepped)\b", re.I)
# "An audience that grew to include the CTO", but not "my duties grew to include the VP role" or "the titles I held grew to".
GREW_TO_INCLUDE = re.compile(r"\b(?:grew|grown|growing|expanded|widened)\s+(?:over\s+time\s+)?to\s+include\s+(?:the|our|its|their|[\w-]+['’]s)\s+"
                             r"(?:[\w-]+['’]s\s+)?\Z", re.I)
_MY_WORK = re.compile(r"\b(?:roles?|titles?|duties|jobs?|positions?|responsibilit\w+|remit|scope|career|work|I|me|mine|my)\b", re.I)
# Whom the updates went to, which is what may grow to include a title: "an audience", "reviews", or "This" of a line before.
_WHO_HEARD = re.compile(r"\b(?:audiences?|readers|readership|attendees|reviews|updates|reporting|briefings)\b|^\W*(?:this|that|it)\b", re.I)


def _level_told(before: str, after: str) -> bool:
    """Whether a title names the level an update was given at or to, rather than one the candidate held."""
    clause = re.split(r"[;:]", before)[-1]
    told = LEVEL_TOLD.search(clause) if LEVEL_NEXT.match(after) else None
    if told is None or _ROSE.search(clause, max(0, told.start() - 60)):
        return False
    return not told["then"] or _KEPT_TOLD.match(after) is not None


def _reading(text: str, start: int, end: int, plural: bool, low: int, high: int,
             own: frozenset[str] = frozenset(), pointers: bool = True) -> str:
    """CLAIMED, OTHERS_TITLE or UNSURE for the title at text[start:end], in the sentence at text[low:high], as the
    shapes above read it, or POINTED where a later clause points back to it as held and may mean another title (#477),
    unless `pointers` is off. `own` holds the words of the candidate's name and of the employers on record: before a
    comma or dash opening a line, as under a signature, they open it as nothing else would (s2-warn)."""
    phrase = text[start:end]
    after = text[end:min(high, end + FRAME_CHARS)]
    lead = text[low:start]
    own_lead = False
    if len(lead) > FRAME_CHARS:
        before = lead[-FRAME_CHARS:]
    else:
        # \x02 marks where the sentence opens, past a bullet or a quotation mark.
        opened = re.match(_OPENING, lead)
        rest = lead[opened.end() if opened else 0:]
        named = re.match(r"((?:[\w'’.&-]+\s+){0,5}[\w'’.&-]+)\s*(?:,|[—–|·/:(]|\s-{1,2})\s*", rest)
        # An employer's name opens a line as yours does: one on record, or one that ends as an organization's does, as
        # "Madison Robotics: Principal ..." or "Madison Robotics (Principal ...)" set out as a role line (adv-role).
        if (named and ((own and all(_bare(word) in own for word in named.group(1).split()))
                       or _organization(named.group(1)))
                and not re.match(r"who\b", rest[named.end():], re.I)):
            rest = rest[named.end():]  # Not before "who", which is said of it: "Alex Rivera, who was ...".
            own_lead = _own_name(named.group(1), own)
        before = "\x02" + rest
    # The sentence up to the title from where it opens, however long, for a claim set off by more than a frame's width.
    opening_mark = re.match(_OPENING, lead)
    whole = before if len(lead) <= FRAME_CHARS else "\x02" + lead[opening_mark.end() if opening_mark else 0:]
    if phrase.endswith(("'s", "’s", "s'", "s’")):
        # "the director's plan" is the director's, but "Served as the director's lead" claims a title like it, and
        # "the director's duties" and "took over the director's team" are the role.
        if CLAIM_FRAMES.search(before):
            # But "I was the CTO's pick", "the VP of Engineering's first hire" and "one of the matron's analysts" say
            # whose you were: a title after "the" owns what follows it, unless that's its role (adv-honest).
            if (re.search(r"\b(?:the|our|their|his|her|my|your|its)\s+\Z", before, re.I) and not OWNS_ROLE.match(after)
                    and not re.match(r"\s+(?:deputy|stand[-\s]?in|replacement|successor|acting|interim|number\s+two|second)\b",
                                     after, re.I)):
                return OTHERS_TITLE
            return CLAIMED
        if SAID_SELF.match(after):
            return CLAIMED
        return UNSURE if (OWNS_ROLE.match(after) and not re.match(r"\s+posts?\b", after)) or TAKES_BEFORE.search(before) \
            else OTHERS_TITLE
    named_next = re.match(r"\s+(?-i:[A-Z][a-z])", after) is not None and re.match(r"\s+(?:I|We)\b", after) is None
    ends = (TITLE_ENDS.match(after) is not None or ROLE_NOUN_AFTER.match(after) is not None) and not named_next
    if NOT_A_JOB.match(after):
        return OTHERS_TITLE  # "a scientist at heart", "a strategist by nature": what someone is like (#421).
    if HELD_RELATIVE.match(after):
        return CLAIMED  # "My manager was the VP of Engineering, a title I held later" (#477).
    if ((GOAL_BEFORE.search(before) or GOAL_AFTER.match(after)) and not GOAL_MET.search(text, end, high)
            and _held_back(text, end) is None):
        return OTHERS_TITLE  # "I hope to become a director", "My target role is VP", "VP is my goal" (#473).
    if UNPAID_OR_INSTEAD.search(before):
        ends = False  # "I volunteer as a tutor", "as software lead rather than as the director": no title claimed.
    if ends and (CLAIM_FRAMES.search(before) or (AS_OPENING.search(before) and AS_BORNE_OUT.match(after))):
        return CLAIMED
    # The same with what's set off inside the clause taken out, set off at any length, or joined by "then" (adv-plain).
    plain = SET_OFF_WHEN.sub("", before) if re.search(r"[,(—–]|\s-", before) else before
    if ends and ((plain != before and CLAIM_FRAMES.search(plain)) or SET_OFF_CLAIM.search(whole) or THEN_TOO.search(plain)
                 or MADE_RANK.search(plain) or LABEL_FRAME.fullmatch(before)):
        return CLAIMED  # "I was, in 2020, the VP", "I was a lead, then VP", "I made VP", "- Title: VP".
    if not UNPAID_OR_INSTEAD.search(before) and CLAIMED_WHATEVER_FOLLOWS.search(before):
        return CLAIMED
    role_noun = ROLE_NOUN_AFTER.match(after) is not None or ROLE_IN_PHRASE.search(phrase) is not None
    holding = HOLDING_FRAME.search(plain)
    if holding and (holding.group(1) or role_noun or (holding.group("bare") and phrase[:1].isupper())):
        return CLAIMED
    if (MY_FRAME.search(before) and role_noun) or (MY_AS_FRAME.search(plain) and not named_next):
        return CLAIMED
    if MY_TITLE_AFTER.match(after) or ((GERUND_OPENING.search(before) or GERUND_AS.search(before))
                                       and GERUND_BORNE_OUT.match(after)):
        return CLAIMED  # "VP of Engineering was my title", "Serving as VP taught me budgets" (adv-plain).
    if _trailing_title(before, after) or (plural and PLURAL_SELF.match(after)):
        return CLAIMED  # "- Led 3 robot launches, VP of Engineering", "Directors such as myself" (adv-plain).
    if (DENIED.search(before) and len(NEGATIVES.findall(text, low, start)) == 1
            and DENIAL_HELD.search(re.split(r"[;:]|,(?!\s*but\b)|\s+and\s+", after, maxsplit=1)[0])):
        return CLAIMED  # "I haven't been VP since 2022", "I wasn't VP at Northbridge, but at Globex" (adv-plain).
    if ends and not plural and re.fullmatch(rf"\x02{_LEADING}(?:(?:currently|now|formerly)\s+)?", before, re.I):
        return CLAIMED  # A title opening its line or sentence says what it's about: "VP of Engineering for 3 launches".
    if (ends and not plural and re.fullmatch(rf"\x02{_LEADING}(?:(?:also|then|later|now|still)\s+)?the\s+", before, re.I)
            and not (DID.match(after) or FRAGMENT_VERB.match(after) or AND_I.match(after) or _set_off_after(after))):
        return CLAIMED  # A sentence or bullet with no verb for the title: "- The VP of Engineering for 3 robot launches".
    if (ends and not plural and re.fullmatch(rf"\x02(?:a|an)\s+(?:(?:{'|'.join(sorted(DESCRIPTORS))})\s+)*", before, re.I)
            and re.match(r"\s+with\b", after)) or re.fullmatch(
                rf"\x02(?:(?:{'|'.join(sorted(DESCRIPTORS))})\s+)+", before, re.I):
        return CLAIMED  # A summary of what you are: "A firmware director with nine years", "Seasoned firmware director".
    if ends and not plural and HOLDER_OPENING.fullmatch(before) and not _set_off_after(after):
        return CLAIMED  # "Hands-on VP of Engineering for 3 launches", "Newly promoted VP of Engineering, led ...".
    if IN_ROLE.search(before) and IN_ROLE_DONE.match(after):
        return CLAIMED  # "In the VP of Engineering role at Globex, I built the bench": done in it, so held.
    if (MY_TITLE_WAS.search(before) and ends) or SAID_SELF.match(after):
        return CLAIMED  # "My title was director", "The VP of Engineering was me", "the VP, Dana Lee, was me".
    if SELF_NEXT.match(after):
        return CLAIMED  # "the VP of Engineering (me)", "(my title then)", "Our VP of Engineering, yours truly,".
    opening = OPENING_SELF.fullmatch(before)
    if opening and (OPENING_DONE_AFTER if opening.group("joined") or opening.group("verb") or opening.group("bare")
                    else OPENING_SELF_AFTER).match(after):
        return CLAIMED  # "A former VP of Engineering, I now advise startups", "While VP of Engineering, I led".
    if ends and _my_thing_said().search(before) and not _set_off_after(after):
        return CLAIMED  # "My badge said Test Engineering Manager".
    # Your own name, said to hold it: "Alex Rivera was the VP", "the VP was Alex Rivera", "Alex Rivera, our VP,".
    subject = OTHER_SUBJECT.search(before)
    was_named = WAS_NAMED.match(after)
    if ((subject and _own_name(subject.group("name") or "", own)) or (was_named and _own_name(was_named.group(1), own))
            or any(found and _own_name(found.group(1), own) for found in (OWN_BEFORE.search(before), OWN_AFTER.match(after)))
            or (own_lead and re.fullmatch(r"\x02(?:(?:the|our|their|his|her|my|a|an|then|now|former|later|also|once)\s+)*",
                                          before, re.I))):
        return CLAIMED
    longer = None if subject else _other_subject_long().search(before)
    if (subject or longer) and SELF_TOO_AFTER.match(after):
        return CLAIMED  # "My manager became VP, and so did I", "Dana Lee became VP after me" (adv-plain).
    question = re.search(r"\?[\"'”’)\]]*\s*$", text[low:high]) is not None
    who = _who_reading(before, after, text[high:high + FRAME_CHARS] if question else "", own)
    if who == CLAIMED:
        return CLAIMED  # "I am an engineer who was ...", "Alex Rivera, who was ...", "Who was the VP? Me.".
    if JOB_TO_ME.match(after):
        return CLAIMED  # "The VP of Engineering job went to me" (adv-next).
    pointer = _pointed_back(text, end, low, high) if pointers else None
    if pointer:
        # "...; I held that title", "...; it was me", unless it may point to someone or something else (adv-next). Any
        # title the sentence names before the pointer may be the one meant, which _claims weighs (#477).
        _at, between, to_person = pointer
        if to_person:
            return UNSURE if _someone_between(between, True) else CLAIMED
        return POINTED if _someone_between(f"{text[low:start]} {between}", False) else CLAIMED
    if (_taken_over(after) or _taken_over(re.sub(r"^\s*[,)—–]\s*", " ", after)) or TAKEN_LATER.search(after)
            or _bare(phrase.split()[0]) in PEERS):
        return UNSURE  # "When the VP left, I took the role", "...; I was her successor", "my peer directors".
    if plural and TOLD_SEVERAL.search(before) and not OWNS_ROLE.match(after) and not ROLE_NOUN_AFTER.match(after):
        return OTHERS_TITLE  # "Reported to directors, vice presidents and later the CTO".
    if (GREW_TO_INCLUDE.search(before) and _WHO_HEARD.search(before) and not _MY_WORK.search(before)
            and not ROLE_NOUN_AFTER.match(after) and not OWNS_ROLE.match(after)):
        return OTHERS_TITLE  # "An audience that grew over time to include the company's CTO".
    if _level_told(before, after):
        return OTHERS_TITLE  # "Reported project status at director and VP level".
    if RECRUITED_FOR.search(before) and ROLE_NOUN_AFTER.match(after):
        return OTHERS_TITLE
    person = _set_off_before().search(before)
    if (person and not (person.group(1) and (all(_bare(word) in own | NAME_OPENERS for word in person.group(1).split())
                                              or _bare(person.group(1).split()[-1]) in ORGANIZATION_WORDS | {"trust", "hospitals"}))
            and (set_off := SET_OFF_AFTER.match(after)) and DID.match(after, set_off.end())
            and _did_something(after, set_off.end())):
        return OTHERS_TITLE
    if DOER.search(before) and (named_after := NAME_THEN_SET_OFF.match(after)) and DID.match(after, named_after.end()):
        return OTHERS_TITLE
    if (not plural and POSSESSED.search(before) and not BEING_POSSESSED.search(before)
            and not ROLE_NOUN_AFTER.match(after)):
        return OTHERS_TITLE  # "My previous manager, the director", "your VP of Engineering": a person, not a title held.
    if (was_named and _bare(was_named.group(2)) not in ORGANIZATION_WORDS
            and not any(_bare(word) in own for word in was_named.group(1).split())):
        return OTHERS_TITLE  # "The principal investigator on the grant was Dana Lee."
    if (subject or longer or who == OTHERS_TITLE) and not SELF_ALSO.search(text, end, high):
        return OTHERS_TITLE
    toward = TOWARD.search(before)
    if toward and not plural and not re.search(rf"\b(?:{toward.group(1)})\s+{_PEOPLE_DET}", toward.group(0), re.I):
        toward = None  # Only plural people go without "the", "a" or the like: "worked alongside product managers".
    if toward and not OWNS_ROLE.match(after) and not ROLE_NOUN_AFTER.match(after):
        word = toward.group(1).lower()
        clause = re.split(r"[,;:]", before)[-1]
        if not (word.startswith("to") and MOVED_BEFORE.search(clause)) and not (word == "for" and STANDS_IN.search(before)):
            return OTHERS_TITLE
    attributed = ATTRIBUTED.search(before)
    if attributed and not plural and not re.search(rf"\s{_PEOPLE_DET}\b", attributed.group(0), re.I):
        attributed = None  # Only plural people go without "the", "a" or the like: "trained junior doctors".
    if attributed and not OWNS_ROLE.match(after) and not ROLE_NOUN_AFTER.match(after):
        return OTHERS_TITLE
    did = DID.match(after)
    if did and DOER.search(before) and _did_something(after, 0):
        return OTHERS_TITLE
    if (AS_SOMEONE.search(before) and AS_SOMEONE_DID.match(after)) or (DOER.search(before) and PROGRESSIVE.match(after)):
        return OTHERS_TITLE  # "As the VP of Engineering asked, I ...", "when the VP of Engineering was hiring" (#473).
    if (RELATIVE_SUBJECT.search(before) and RELATIVE_VERB.match(after) and not ROLE_NOUN_AFTER.match(after)
            and not TAKES_BEFORE.search(before)
            and not re.search(r"\b(?:took|take|taking|taken|assumed|inherited|filled|covered|stepped\s+into|succeeded"
                              r"|replaced|moved\s+into|got|given|offered)\b", before, re.I)):
        return OTHERS_TITLE  # "the bench that the VP of Engineering approved", "the person the CTO called" (#473).
    named = NAMED_BEFORE.search(before)
    if (named and SET_OFF_END.match(after) and _bare(named.group(1) or "") in PERSON_LEADS
            and not all(_bare(word) in own for word in named.group(2).split())):
        return OTHERS_TITLE
    among = AMONG.search(before)
    if among and re.search(r"\bamong(?:st)?\s", among.group(0), re.I):
        among = None  # "Among the directors, Dana Lee backed the plan" puts no one among them but Dana Lee.
    if plural and not among and not SELF_IN_SENTENCE.search(text, low, high):
        return OTHERS_TITLE
    if (DENIED.search(before) and DENIAL_ENDS.match(after) and len(NEGATIVES.findall(text, low, start)) == 1
            and not HELD_AFTER_DENIAL.search(after) and _bare(phrase.split()[0]) not in EVALUATIVE):
        return OTHERS_TITLE
    if (LACKED_TITLE.search(before) and DENIAL_ENDS.match(after) and not NEGATIVES.search(text, low, start)
            and not HELD_AFTER_DENIAL.search(after) and _bare(phrase.split()[0]) not in EVALUATIVE):
        return OTHERS_TITLE  # "I lack a nurse manager title", "Without a director title, I led ..." (#473).
    if AND_I.match(after) and not re.search(r"\b(?:other|fellow|peer)\s+\Z", before, re.I):
        return OTHERS_TITLE
    return UNSURE


# What makes a title the subject of a clause of its own, so it isn't read as the one before it is: "and the VP was me".
STARTS_CLAUSE = re.compile(r"\s+(?:was|is|were|are|became|has|had|\w+ed)\b", re.I)


def _sentence_bounds(text: str) -> list[int]:
    """Where each sentence of a line ends, in order, so the one a title stands in is found by bisection."""
    return [m.end() for m in SENTENCE_BREAK.finditer(text)]


def _sentence_at(bounds: list[int], at: int, length: int) -> tuple[int, int]:
    """Where the sentence holding text[at] starts and ends, from _sentence_bounds."""
    k = bisect.bisect_right(bounds, at)
    low, high = bounds[k - 1] if k else 0, bounds[k] if k < len(bounds) else length
    # Read no further than a frame's width either way, so a line with no sentence breaks costs what short ones do.
    return max(low, at - 2 * FRAME_CHARS), min(high, at + 2 * FRAME_CHARS)


@functools.lru_cache(maxsize=16)
def _title_spans(line: str, own: frozenset[str] = frozenset()) -> tuple[tuple[str, tuple[str, ...], list[str], int, bool], ...]:
    """The titles in one line that aren't plainly someone else's, as _claims gives them: each as written, as compared,
    with the words before it on its line, where it starts in _title_line(line), and whether the line claims it plainly.
    Kept for the last few lines read, since the role checks read each line's titles several times (#385)."""
    return tuple((phrase, key, before, start, sure)
                 for phrase, key, before, start, _end, _several, sure in _claims(_Words(line), own))


# Where a job in lowercase, alone, is a title too: after "the", "a", "my", a count or a possessive, as in "the three
# directors" or "the company's directors"; after "as", "now", "while" or "then"; and after "promotion to" (s2-warn).
# Each is read as any title is, so "reported to the director" passes.
LOWERCASE_CUES = {"the", "a", "an", "our", "their", "your", "his", "her", "its", "my", "each", "every", "one", "two",
                  "three", "four", "five", "six", "seven", "eight", "nine", "ten", "as", "now", "while", "then", "once",
                  "formerly"}


def _lowercase_roles(words: _Words) -> list[Span]:
    """Jobs in lowercase, alone, where LOWERCASE_CUES or a possessive come right before them, or "promotion to", that
    _spans doesn't find."""
    found: list[Span] = []
    raw = words.raw
    for i, token in enumerate(raw):
        word = re.sub(r"[^\w'’]+$", "", token)
        if not i or not word.isalpha() or not word.islower() or not _role_word(word):
            continue
        if _bare(word) in GENERIC_ROLES | {"lead", "leads", "staff", "member", "members"} or _title_word(word) in THING_ROLES:
            continue
        before = raw[i - 1]
        cue = _bare(before)
        if _ends_phrase(before) or not (cue in LOWERCASE_CUES or cue.isdigit() or _possessive(before) or (
                cue == "to" and i > 1 and _bare(raw[i - 2]) in ("promotion", "promoted"))):
            continue
        found.append((word, _title_key([word]), words.starts[i], words.starts[i] + len(word), _plural(word)))
    return found


def _claims(words: _Words, own: frozenset[str] = frozenset(), holds: Callable[[tuple[str, ...]], bool] | None = None
            ) -> list[tuple[str, tuple[str, ...], list[str], int, int, bool, bool]]:
    """The titles a line of a draft gives that aren't plainly someone else's, as (phrase, key, words before, start,
    end, whether it names several people, whether the line claims it plainly). One the line doesn't place, joined by
    "and", "or" or a comma to one before it that it does, is read as that one is: "reported to the VP of Engineering and
    the Director of Robotics", "I was VP of Engineering and CTO". A later "I held that title" after several titles
    claims each where `holds`, which says whether the record holds a title, holds none of them, and leaves each unsure
    where it holds one, or where there's no `holds` to ask (#477)."""
    found: list[tuple[str, tuple[str, ...], list[str], int, int, bool, bool]] = []
    text = words.text
    bounds = _sentence_bounds(text)
    last: tuple[int, str, bool] | None = None
    seen: set[tuple[int, int]] = set()
    spans = _spans(words)
    placed = _Nearby([(span[2], span[3]) for span in spans])
    lowercase = [span for span in _lowercase_roles(words) if not placed.overlapping(span[2], span[3])]
    weak = {(span[2], span[3]) for span in lowercase}
    ordered = sorted(spans + lowercase, key=lambda span: (span[2], span[3]))
    starts = [span[2] for span in ordered]
    for phrase, key, start, end, plural in ordered:
        if (start, end) in seen:
            continue
        seen.add((start, end))
        low, high = _sentence_at(bounds, start, len(text))
        reading = _reading(text, start, end, plural, low, high, own)
        if reading == POINTED:
            # "That title" may be any title named before it in the sentence, but not a person, as "my manager" is. The
            # nearest is the one meant where the line gives it to the candidate and the record holds it, unless the
            # pointer says the title came later or was someone else's first: "The CTO hired me as a Senior Firmware
            # Engineer; I held that title for 3 years" says nothing of the CTO's, "...; later I held that title myself"
            # may.
            pointer = _pointed_back(text, end, low, high)
            at = pointer[0] if pointer else high
            others = [span for span in ordered[bisect.bisect_left(starts, low):bisect.bisect_left(starts, at)]
                      if span[2] != start and not (((span[2], span[3]) in weak or _bare(span[0]) in PERSON_NOUNS)
                                                   and POSSESSED.search(text[max(low, span[2] - FRAME_CHARS):span[2]]))]
            nearest = others[-1] if others and others[-1][2] > start else None
            if (holds is not None and nearest is not None and holds(nearest[1])
                    and not POINTED_LATER.search(re.split(r"[.!?]", text[at:at + FRAME_CHARS], maxsplit=1)[0])
                    and _reading(text, nearest[2], nearest[3], nearest[4], low, high, own, pointers=False) == CLAIMED):
                reading = _reading(text, start, end, plural, low, high, own, pointers=False)
            else:
                reading = UNSURE if others and (holds is None or any(holds(span[1]) for span in others)) else CLAIMED
        if (reading == UNSURE and last is not None and last[1] != UNSURE and last[0] <= start
                and JOINED_TITLES.fullmatch(text, last[0], start) and not ROLE_NOUN_AFTER.match(text, end)
                and not STARTS_CLAUSE.match(text, end) and _bare(phrase.split()[0]) not in PEERS
                # After a denial only "or" and "nor" join: "never a manager or a director", not "not a manager, a
                # director".
                and not (last[2] and not re.match(r"\s*,?\s*(?:or|nor)\b", text[last[0]:start]))):
            reading = last[1]
        # A lone lowercase job someone else holds, as "my manager, the VP", says nothing of the title after it.
        if (start, end) in weak and reading == OTHERS_TITLE and POSSESSED.search(text[max(low, start - FRAME_CHARS):start]):
            last = None
        else:
            last = (end, reading, bool(DENIED.search(text, low, start)))
        if reading != OTHERS_TITLE:
            found.append((phrase, key, words.before(start), start, end, plural, reading == CLAIMED))
    return found


def _possessive(token: str) -> bool:
    """Whether a word as written owns what follows it: "Lin's", "the team's", "other teams'"."""
    return bool(re.search(r"(?:['’]s|s['’])[^\w'’]*$", token, re.I))


# Numbers written as words, which stand for people where nothing follows them: "Hired 4 engineers, and two were promoted".
NUMBER_WORDS = {"two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "twenty",
                "dozen"}
# Words that count people without being a title's: "several engineers", "one engineer", "fellow engineers".
QUANTITIES = {"one", "several", "many", "few", "multiple", "numerous", "dozens", "hundreds", "fellow", "other", "new",
              "more", "most", "some", "any", "every", "each", "all", "both", "various", "existing", "former", "two"}
# Nouns that name someone who isn't the candidate, as the subject of a promotion: "a report I hired was promoted".
PEOPLE = {"report", "hire", "mentee", "teammate", "colleague", "peer", "member", "engineer", "developer", "analyst",
          "intern", "person", "people", "staff", "student", "apprentice"}
# A word for a person, after which a title set off by commas is theirs: "My manager, the VP of Engineering, asked me".
# "My predecessor" isn't one: a predecessor's title is the one the candidate went on to hold.
PERSON_NOUNS = PEOPLE | {"boss", "mentor", "sponsor", "colleague", "coworker", "peer", "client", "customer", "friend",
                         "teammate", "counterpart", "champion", "advocate", "reference", "referee", "contact", "coach",
                         "advisor", "adviser", "supervisor", "partner", "founder", "investor", "manager", "lead",
                         # Family and the people at home: "My father was a surgeon" (#421).
                         "mother", "father", "mom", "mum", "dad", "parent", "stepmother", "stepfather", "brother",
                         "sibling", "wife", "husband", "spouse", "fiance", "fiancee", "son", "daughter", "aunt", "uncle",
                         "cousin", "grandmother", "grandfather", "grandma", "grandpa", "grandparent", "niece", "nephew",
                         "neighbour", "neighbor", "roommate", "flatmate"}


@functools.lru_cache(maxsize=16)
def known_titles(sources: str) -> frozenset[tuple[str, ...]]:
    """The titles the sources hold as the candidate's: each role heading's and headline's title, each title of a role
    line that isn't about someone else, and each title a line plainly claims for the candidate (#283, #351). Kept for the
    last few sources read, since every document of every ready draft is held to the same ones (#792)."""
    known: set[tuple[str, ...]] = set(ORDINARY_TITLES)
    rows = [row.strip() for row in sources.splitlines()]
    # A section for other people or goals approves nothing: "## References", "## Career goals" (#380).
    elsewhere = _sections_elsewhere(rows)
    employers = frozenset(_bare(word) for row in rows if row.startswith("### ")
                          for word in (_role_parts(row)[:1] or [""])[0].split()) - {""}
    for number, row in enumerate(rows):
        if row.startswith(("#### ", "= ")):
            known.add(_title_key(_title_line(row.removeprefix("= ")).split("|")[0].split()))
        # A role line in a fact bank's timeline names the candidate's title: "Lakeshore Instruments, Embedded Software
        # Engineer, Milwaukee, WI, Aug 2012 – Jun 2017".
        # One about someone else names theirs: "Reference: Dana Lee, VP of Engineering, Northbridge Robotics, 2017 –
        # 2026" (#322).
        # One whose other parts hedge its title or give it to someone else approves nothing, as a line of its own doesn't:
        # "Ward Manager (interviewed, 2021)", "Ward Manager (my manager, 2019 – 2021)" (#431).
        if (number not in elsewhere and _role_line(row) is not None and not _about_others(row)
                and not _denied_after(row) and not HEDGE_PHRASES.search(_title_line(row))
                and not any(_bare(word) in ROLE_LINE_HEDGES for word in _title_line(row).split())
                and not ("(" in row and _note_hedges(row[row.index("("):], employers))):
            parts = _role_parts(row)
            if not any(_hedged_part(part) for part in parts if not _title_field(part)):
                known.update(_role_line_titles(parts))
    vocab = set(RANKS) | QUALIFIERS | ROLE_NOUNS | {word for title in known for word in title}
    for number, row in enumerate(rows):
        if number in elsewhere:
            continue
        words = _Words(row)
        last: tuple[int, bool] | None = None
        for phrase, key, start, end, _several in _spans(words):
            before, after = words.before(start), words.after(end)
            possessive = phrase.endswith(("'s", "’s", "s'", "s’"))
            owned = not possessive and _owned(before, after, phrase, vocab, employers)
            # "Served as Staff Engineer and Software Lead on 3 robot launches": a title joined to one the line claims.
            if (not owned and not possessive and last is not None and last[1] and last[0] <= start
                    and re.fullmatch(r"\s*(?:,|,?\s*(?:and|&))\s*", words.text[last[0]:start])
                    and not any(_denies(_bare(word)) for word in phrase.split()) and _owned_next(after)
                    and not _denied_after(after)
                    and _plain(re.split(r"[.;!?|·•]|\s[–—-]\s", after, maxsplit=1)[0].split())):
                owned = True
            last = (end, owned)
            if owned:
                qualified = _qualified(key, after)
                if _unknown_lead(before, phrase, vocab):
                    at = len(qualified) - len(key)
                    qualified = (*qualified[:at], KEPT + qualified[at], *qualified[at + 1:])
                known.add(qualified)
    return frozenset(known)


# Marks a word of a known title that leaving words out keeps, as it keeps "Deputy": "Tech" of "Tech lead" (#397).
KEPT = "!"


def _unknown_lead(before: list[str], phrase: str, vocab: set[str] | frozenset[str]) -> bool:
    """Whether a title opens its line, or its clause, with a capitalized first word that no title on record has, as
    "Tech" in "Tech lead on the freight billing pipeline rebuild" or "Aspiring" in "Aspiring VP of Engineering". Such a
    word may be what makes the title less than it seems, so it's kept: the title approves itself, not "VP of
    Engineering" (#351, #397)."""
    first = phrase.split()[0] if phrase else ""
    tokens = _clause_tokens(before) or []
    return (not any(_bare(word) for word in tokens) and first[:1].isupper() and _title_word(first) not in vocab)


def _qualified(key: tuple[str, ...], after: str) -> tuple[str, ...]:
    """A title's key with a word that lowers its rank or makes it temporary, written after it as an aside, put before
    it: "Firmware Director (Acting)", "Firmware Director, Interim" and "Director of Firmware in Training" are "Acting
    Firmware Director", "Interim Firmware Director" and "Trainee Director of Firmware". A title that has such a word
    already is left as it is: "Acting Firmware Director (interim, 9 months)" (#381)."""
    if any(word in KEPT_QUALIFIERS for word in key):
        return key
    if re.match(r"\s+in[\s-]+training\b", after, re.I):
        return ("trainee", *key)
    aside = re.match(r"\s*(?:[(\[,:]|\s[-–—|])\s*([A-Za-z][\w-]*)\s*(?:$|[)\],;:.|]|\s[-–—]\s|\s+\d|"
                     r"\s+(?:for|at|in|from|since|until|during|of)\b)", after, re.I)
    if aside and _title_word(aside.group(1)) in KEPT_QUALIFIERS:
        return (_title_word(aside.group(1)), *key)
    return key


# Ranks that raise a title written after it as an aside: "Principal Firmware Engineer, Senior" (#410).
RAISING = {"senior", "sr", "snr", "staff", "principal", "distinguished", "chief", "lead", "executive", "head"}
# What sets an aside after a title apart from it: a bracket, a comma, a colon or a dash with spaces round it.
_ASIDE = re.compile(r"\s*(?:[(\[,:]|\s[-–—])\s*")
# What may end an aside after a title: the line's end, punctuation, a dash, a date or what it was for or where.
_ASIDE_END = re.compile(r"\s*(?:$|[)\],;:.!?|]|[-–—]\s|\d|(?:for|at|in|from|since|until|during|on|with|of|and|by|to|"
                        r"across|over|under|between)\b)", re.I)


def _raised(key: tuple[str, ...], after: str, skip: frozenset[str] | set[str]) -> tuple[tuple[str, ...], int] | None:
    """The title a draft gives with a word written after it, as an aside, that raises its rank or names its field,
    read as the sources' _qualified reads a word that lowers it, and where the aside ends in what follows the title:
    "Principal Firmware Engineer, Senior" and "Principal Firmware Engineer – Lead" are "Senior Principal Firmware
    Engineer" and "Lead Principal Firmware Engineer", and a role noun that leads others, alone with a field after it,
    "Lead (Firmware)", "Lead, Robotics Software" or "Manager, Robotics", is "Firmware Lead", "Robotics Software Lead" or
    "Robotics Manager". Not "Nurse, surgical ward", which says where. None when nothing such follows. `skip` holds words
    that name no field: the candidate's, the employers' and the places on record (#410)."""
    aside = _ASIDE.match(after)
    if not aside or any(word in KEPT_QUALIFIERS for word in key):
        return None
    rest = after[aside.end():]
    words: list[str] = []
    for match in _TOKEN.finditer(rest):
        token = match.group(0)
        word = _bare(token)
        if (not word or word in skip or word in TITLE_STOPS or _dated(word) or not _describes(word)
                or re.fullmatch(r"[A-Z]{2}[.,;:)\]]*", token) or len(words) == 5):
            return None
        words.append(_title_word(token))
        if re.search(r"[)\],;:.!?]$", token) or _ASIDE_END.match(rest, match.end()):
            break
    else:
        return None
    consumed = aside.end() + match.end() - (len(match.group(0)) - len(match.group(0).rstrip(",;:.!?")))
    number = re.match(r"\s+\d{1,3}\b", rest[match.end():]) if consumed == aside.end() + match.end() else None
    consumed += number.end() if number else 0  # "Manager, Ward 7"
    if all(word in RAISING for word in words):
        return (*words, *key), consumed
    if len(key) == 1 and key[0] in LEAD_HEADS and not any(_role_noun([word], 0) for word in words):
        return (*words, *key), consumed
    return None


# Role nouns for someone who leads others, whose field written after them is part of the title: "Lead, Firmware",
# "Manager, Robotics", "Director (Product)" (#410).
LEAD_HEADS = {"lead", "leader", "manager", "director", "head", "supervisor", "chief", "coordinator", "officer", "vp",
              "svp", "evp", "avp", "president", "chair", "chairman", "chairwoman", "chairperson", "dean",
              "superintendent", "foreman", "matron", "administrator", "architect", "controller", "principal"}


# Words of a heading over lines about other people or goals: "## References", "### Mentors", "## Career goals" (#380).
ELSEWHERE_HEADINGS = PEOPLE_NOUNS_LABELS | GOALS | {"people", "network", "recommendation", "recommendations",
                                                   "testimonial", "testimonials", "endorsement", "endorsements"}


def _sections_elsewhere(rows: list[str]) -> set[int]:
    """The numbers of the rows under a heading for other people or goals, up to the next heading as high (#380)."""
    found: set[int] = set()
    level = 0
    for number, row in enumerate(rows):
        heading = re.match(r"(#{1,6})\s+(.*)", row)
        if heading and not row.startswith("#### "):
            if level and len(heading.group(1)) > level:
                found.add(number)
                continue
            words = {_title_word(word) for word in heading.group(2).split()} | {_bare(word) for word in heading.group(2).split()}
            level = len(heading.group(1)) if words & ELSEWHERE_HEADINGS else 0
            if level:
                found.add(number)
        elif level:
            found.add(number)
    return found


# Words that lower a title's rank, share it, make it temporary or a trainee's, or make it less than the title alone,
# which leaving words out never drops: "Deputy VP of Engineering" isn't "VP of Engineering", nor "Acting Firmware
# Director" "Firmware Director", nor "Fractional CTO" "CTO" (#381).
KEPT_QUALIFIERS = {"deputy", "assistant", "asst", "associate", "assoc", "vice", "acting", "interim", "intern", "trainee",
                   "apprentice", "junior", "jr", "co", "sub", "temporary", "temp", "provisional", "student", "graduate",
                   "probationary", "volunteer", "fractional", "part", "adjunct", "visiting", "advisory", "honorary",
                   "shadow", "elect", "designate"}


def _held(key: tuple[str, ...], known: Set[tuple[str, ...]]) -> bool:
    """Whether a title is one of the known ones, or one with words left out, in order, keeping the head noun and every
    word that lowers the rank: "Principal Engineer" stands for "Principal Firmware Engineer" and "Manager" for "Firmware
    Engineering Manager", but "VP of Engineering" doesn't stand for "Deputy VP of Engineering", "Director of Firmware"
    for "Assistant Director of Firmware" or "Firmware Engineering Manager" for "Firmware Engineering Manager Intern". The
    titles a resume names without claiming them, such as hiring manager, stand only for themselves (#381)."""
    if key in known:
        return True

    def within(title: tuple[str, ...]) -> bool:
        if title in ORDINARY_TITLES:
            return False
        plain = tuple(word.removeprefix(KEPT) for word in title)
        rest = iter(plain)
        if not all(word in rest for word in key):
            return False
        head = _head_noun(plain)
        kept = [word for k, word in enumerate(plain) if word in KEPT_QUALIFIERS or k == head or title[k].startswith(KEPT)]
        rest = iter(key)
        return all(word in rest for word in kept)
    return any(within(title) for title in known)


def _head_noun(title: tuple[str, ...]) -> int | None:
    """Where a title's head noun stands: its last role noun before "of" or "for", as "Director" in "Director of
    Firmware", "Engineer" in "Principal Firmware Engineer" and "Intern" in "Firmware Engineering Manager Intern"."""
    cut = next((k for k, word in enumerate(title) if k and word in ("of", "for")), len(title))
    return next((k for k in range(cut - 1, -1, -1) if _role_noun(title, k)), None)


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + r"\s+".join(re.escape(word) for word in phrase.split()) + r"(?!\w)", re.I)


def _sentence_words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[\w'+]+", without_citations(text).lower().replace("’", "'")))


@functools.lru_cache(maxsize=16)
def _source_sentences(sources: str) -> frozenset[tuple[str, ...]]:
    """Each sentence of the sources, as _sentence_words reads it, kept as known_titles keeps its titles (#792)."""
    return frozenset(_sentence_words(said) for row in sources.splitlines() for said in SENTENCE_END.split(_title_line(row)))


class _Sentences:
    """A line's sentences, split once, each compared with the sources' the first time it's asked about, so a long line
    costs no more per title than a short one (#369)."""

    def __init__(self, text: str, said: Set[tuple[str, ...]]) -> None:
        self.text = text
        self.said = said
        self.begins: list[int] = []
        self.ends: list[int] = []
        begin = 0
        for match in SENTENCE_END.finditer(text):
            self.begins.append(begin)
            self.ends.append(match.start())
            begin = match.end()
        self.begins.append(begin)
        self.ends.append(len(text))
        self.copied: dict[int, bool] = {}

    def copied_at(self, place: int) -> bool:
        """Whether the sentence holding a place in the text says word for word what a sentence of the sources says."""
        i = max(bisect.bisect_right(self.begins, place) - 1, 0)
        if i not in self.copied:
            sentence = _sentence_words(self.text[self.begins[i]:self.ends[i]])
            self.copied[i] = bool(sentence) and sentence in self.said
        return self.copied[i]


def _no_one_else(body: str, sources: str) -> frozenset[str]:
    """The words of names that are no one else's: the candidate's, from the name lines of the draft and the sources,
    and the employers' on record. A title set off by commas after one of them isn't someone else's (#376)."""
    found: set[str] = set()
    for row in f"{body}\n{sources}".splitlines():
        row = row.strip()
        if row.startswith("# "):
            found.update(_bare(word) for word in row[2:].split())
        elif row.startswith("### "):
            parts = _role_parts(row)
            found.update(_bare(word) for word in (parts[0].split() if parts else []))
    return frozenset(word for word in found if word)


def title_errors(body: str, sources: str, guard: dict[str, Any], label: str, kind: str = "resume", target: str = "",
                 warnings: list[str] | None = None, rows_out: dict[str, set[int]] | None = None) -> list[str]:
    """Titles the draft gives that the record doesn't hold. Role headings are checked against the heading source on
    their own, and a letter's greeting names its reader, so neither is read here. The job's own title may head a
    resume, as what it's applying for, and a letter may name it anywhere; in a resume's body it's a claim like any
    other. A title under headline_titles in [guard] passes on the headline alone: approving what a resume calls you
    isn't approving a role you held. rows_out, when given, gains the rows of the body, from 0, each finding is for."""
    known = known_titles(sources)
    approved = guard.get("headline_titles", [])
    approved = [approved] if isinstance(approved, str) else approved if isinstance(approved, list) else []
    headline = {_title_key(_title_line(str(title)).split()) for title in approved}
    role = _title_key(_title_line(target).split()) if target.strip() else None
    errors: list[str] = []
    given: set[str] = set()
    # A heading the sources write as it is, such as the name line or "## Experience", claims nothing new. A resume's
    # role headings are compared with the record whole, by check_resume_structure. Any other heading is a claim (#282).
    sourced = {row.strip() for row in sources.splitlines() if row.strip().startswith("#")}
    said = _source_sentences(sources)
    own = _no_one_else(body, sources)
    # Words after a title that name no field it has: the candidate's name, an employer's first word and the places on
    # record, as in "Director, Northbridge Robotics" or "Manager, Madison, WI" (#410).
    rows_all = [row.strip() for row in f"{body}\n{sources}".splitlines()]
    skip = {_bare(word) for row in rows_all if row.startswith("# ") for word in row[2:].split()}
    skip |= {_bare(part.split()[0]) for row in rows_all if row.startswith("### ") for part in _role_parts(row)[:1]
             if part.split()}
    skip |= {_bare(word) for row in rows_all if row.startswith("#### ") for part in _role_parts(row)[1:]
             for word in part.split()}
    held: dict[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...] | None, bool], bool] = {}
    rows: list[str] | None = None
    for at, row in enumerate(body.splitlines()):
        row = row.strip()
        if row in sourced or (kind == "resume" and row.startswith(("### ", "#### "))) or GREETING.match(row):
            continue
        on_headline = row.startswith("= ")
        allowed = {*known, *headline} if on_headline else set(known)
        whole_job = role is not None and (on_headline or kind in ("letter", "answer"))
        if role is not None and whole_job:
            allowed.add(role)
        words = _Words(row)
        sentences: _Sentences | None = None
        # Where the next title is looked for in the line as written. Titles come in order, so each search starts where
        # the last one was found, and the line is read through once however many titles it gives (#369).
        cursor = 0
        bounds: list[int] | None = None
        for phrase, key, before, start, end, several, sure in _claims(words, own, functools.partial(_held, known=allowed)):
            whole = _whole_title_end(words.text, target, start, end) if whole_job else None
            if whole is not None and _Clauses(words.text).applying(start, whole):
                continue  # The job's own title in parts, written whole as the role applied for (#530).
            # "Firmware Director (Acting)" is "Acting Firmware Director" (#381), and needs no more than the record's
            # "Firmware Director" to understate it. "Principal Firmware Engineer, Senior" is "Senior Principal Firmware
            # Engineer", and "Lead, Firmware" is "Firmware Lead", "Lead Firmware" or "Lead of Firmware": raised, it's
            # held only as raised (#410).
            qualified = _qualified(key, words.after(end))
            raised_at = _raised(key, words.after(end), skip) if not on_headline else None
            raised = raised_at[0] if raised_at else None
            if (key, qualified, raised, on_headline) not in held:
                held[key, qualified, raised, on_headline] = (
                    any(_held(form, allowed) for form in _raised_forms(raised)) if raised is not None
                    else _held(key, allowed) or (qualified != key and _held(qualified, allowed)))
            if held[key, qualified, raised, on_headline]:
                continue
            # A sentence that says word for word what a sentence of the sources says claims nothing they don't: "Staff
            # Engineer hiring panel: interviewed 30 candidates".
            sentences = sentences or _Sentences(words.text, said)
            if sentences.copied_at(start):
                continue
            if not (sure or on_headline or row.startswith("#")):
                # A title the line doesn't say is yours, or someone else's, is shown for you to check (s2-warn).
                bounds = bounds if bounds is not None else _sentence_bounds(words.text)
                low, high = _sentence_at(bounds, start, len(words.text))
                note = _unsure_message(label, re.sub(r"(?:'s|’s|(?<=s)'|(?<=s)’)$", "", phrase),
                                       words.text[low:high].strip(), _looks_denied(before))
                if warnings is not None and note not in warnings:
                    warnings.append(note)
                continue
            # Quoted as the draft writes it, "Staff-level", "Sr." and "V.P." included, and without a possessive, so a
            # search of the draft finds it. Once one isn't found, the rest of the line is quoted as read (#383).
            phrase = re.sub(r"(?:'s|’s|(?<=s)'|(?<=s)’)$", "", phrase)
            pattern = _title_pattern(phrase)
            written = pattern.search(row, cursor)
            # A title the line names more than once is quoted with the words around the one meant, on a line short
            # enough to read through again (#397).
            where = None
            if written and len(row) <= WHERE_CHARS:
                every = list(pattern.finditer(row))
                if len(every) > 1:
                    written = every[min(len(pattern.findall(words.text, 0, start)), len(every) - 1)]
                    lead = re.search(r"(?:\S+\s+){0,4}$", row[:written.start()])
                    tail = re.match(r"(?:\s*\S+){0,3}", row[written.end():])
                    # Within its sentence.
                    before_it = re.split(r"(?<=[.!?])\s", lead.group(0) if lead else "")[-1]
                    after_it = re.split(r"(?<=[.!?])\s", tail.group(0) if tail else "", maxsplit=1)[0]
                    where = f"{before_it}{written.group(0)}{after_it}".strip()
            cursor = written.start() if written else len(row)
            phrase = written.group(0) if written else phrase
            if raised_at:
                phrase += words.after(end)[:raised_at[1]]  # "Lead, Firmware": with the words that raise it (#410).
            hint = ", or add it to headline_titles under [guard] in profile/search.toml" if on_headline else ""
            if rows is None:
                rows = [_title_line(row) for row in sources.splitlines()]
            # The fix offered is a title the record holds, never the job's own, which a letter may only name (#530).
            record_titles = allowed if role is None or role in known else allowed - {role}
            message = _title_message(label, phrase, several, hint, _looks_denied(before),
                                     _fuller(raised or key, record_titles, rows), where)
            if message not in given:
                given.add(message)
                errors.append(message)
            if rows_out is not None:
                rows_out.setdefault(message, set()).add(at)
    return errors


def _title_pattern(phrase: str) -> re.Pattern[str]:
    """A title as a draft may write it: its words with spaces, stops, hyphens or markup between, and an abbreviation
    with or without stops, as "V.P." for VP (#383)."""
    return re.compile(r"[\s/.\-‐‑*_`]+".join(_written_word(word) for word in phrase.split()), re.I)


# The longest line whose repeated titles are quoted with the words around them.
WHERE_CHARS = 2000


def _raised_forms(raised: tuple[str, ...] | None) -> list[tuple[str, ...]]:
    """The orders a raised title may be held in: "Firmware Lead", and for a role noun with its field after it, as
    written, "Lead Firmware", or with "of", "Director of Firmware" (#410)."""
    if raised is None:
        return []
    if raised[0] in RAISING or len(raised) < 2:
        return [raised]
    head, field = raised[-1], raised[:-1]
    return [raised, (head, *field), (head, "of", *field)]


def _title_message(label: str, phrase: str, several: bool, hint: str, denied: bool, record: str | None,
                   where: str | None = None) -> str:
    """What to say of a title a draft gives that the record doesn't hold, with a fix that applies: a line that reads as
    denying it is told how to deny it plainly, never to add it to the fact bank; one that leaves out a word the record's
    title keeps is told the record's title; anything else how to write it as someone else's or as held (#352, #383).
    `where` quotes the words around it, for a title its line names more than once (#397)."""
    found = f"{label} gives a title your record doesn't hold: {phrase!r}" + (f", where it says {where!r}." if where else ".")
    if denied:
        words = phrase.split()
        while len(words) > 1 and _bare(words[0]) in HELD_ANYWAY:
            words.pop(0)
        plain = " ".join(words)
        return (f"{found} If you mean you didn't hold it, say so plainly, with the negative right before the title and "
                f"nothing after it that says you held it at another time, as in not {_article(plain)} {plain}.")
    whose = (f"If they're other people, say how you worked with them, as in worked with the {phrase} or hired 2 "
             f"{phrase}." if several else f"If it's someone else's, say whose, as in reported to or worked with the "
             f"{phrase}.")
    if record is not None:
        return (f"{found} Your record has {record!r}, and leaving words out of a title keeps its head noun and any word "
                f"such as Deputy, Assistant, Vice, Acting or Intern, so write {record!r}{hint}. {whose}")
    held = "" if several else f" If you held it, your fact bank has to say so, as in Served as {phrase}."
    return f"{found} Use a title from your role headings, or one with words left out{hint}. {whose}{held}"


# The title a finding says a line gives and the record doesn't hold, as _title_message and experience_title_errors quote
# it: by repr(), so in single quotes, or double ones around a title with an apostrophe.
_NOT_HELD_TITLE = re.compile(r"gives a title your record doesn't hold(?: as experience you have)?: "
                             r"('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")")


# A win finding's parts, as award_errors writes them, each quote by repr().
_WIN_CLAIMED = re.compile(r"^.+? claims a win in (?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"), but your sources say (?P<called>[^:]+): "
                          r"(?P<fact>'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\. Say what the record says\.$")


def titles_claimed(findings: list[str]) -> list[str]:
    """The titles these findings say a line gives that the record doesn't hold, once each, in order: what confirming the
    line would let it claim, for the question to name (#580)."""
    found: list[str] = []
    for finding in findings:
        for match in _NOT_HELD_TITLE.finditer(finding):
            try:
                title = ast.literal_eval(match.group(1))
            except (ValueError, SyntaxError):
                continue
            if isinstance(title, str) and title not in found:
                found.append(title)
    return found


def wins_claimed(findings: list[str]) -> list[dict[str, str]]:
    """What the record calls each win these findings say a line claims, once each, in order, as {"called": "finalist",
    "fact": the source line}, for the question to quote before the line is confirmed."""
    found: list[dict[str, str]] = []
    for finding in findings:
        said = _WIN_CLAIMED.match(finding)
        win = {"called": said["called"], "fact": str(ast.literal_eval(said["fact"]))} if said else None
        if win and win not in found:
            found.append(win)
    return found


def _unsure_message(label: str, phrase: str, sentence: str, denied: bool = False) -> str:
    """What to say of a title a draft gives that the record doesn't hold, where the line doesn't say whose it is: a
    warning, which doesn't block the draft, saying what to check (s2-warn). A line with a negative before the title is
    told how to deny it plainly, never to add it to the fact bank. Any other is told what to do in each case: someone
    else's or one you held can stay, and one that reads as yours but wasn't changes (#473)."""
    quoted = sentence if len(sentence) <= 160 else sentence[:157] + "..."
    if denied:
        return (f"{label} names a title your record doesn't hold, {phrase!r}, in {quoted!r}, and may not deny it. "
                f"{_PLAIN_DENIAL}{_plain_denial(phrase)}.")
    return (f"{label} names a title your record doesn't hold, {phrase!r}, in {quoted!r}, without saying whose it is. "
            f"If it's someone else's, it can stay as it is. If you held it, it can stay too, and a line in your fact bank "
            f"that says so, as in Served as {phrase}, lets it pass. If it reads as yours and you didn't hold it, say whose "
            f"it is, as in reported to the {phrase}, or use a title your record holds.")


# How to deny a title plainly, which a message ends with a title's plain form after (#383).
_PLAIN_DENIAL = ("If you mean you didn't hold it, say so plainly, with the negative right before the title and nothing "
                 "after it that says you held it at another time, as in ")


def _plain_denial(phrase: str) -> str:
    """"not a VP of Engineering": a title as denied, without the words before it that a denial would hold anyway."""
    words = phrase.split()
    while len(words) > 1 and _bare(words[0]) in HELD_ANYWAY:
        words.pop(0)
    plain = " ".join(words)
    return f"not {_article(plain)} {plain}"


def _article(phrase: str) -> str:
    return "an" if phrase[:1].lower() in "aeiou" else "a"


def _written_word(word: str) -> str:
    """A pattern for one word of a title as a draft may write it: an abbreviation in capitals with or without stops or
    hyphens between its letters, as "V.P." or "V-P" for VP (#383)."""
    if word.isupper() and 1 < len(word) <= 5:
        return r"[.\-]?".join(re.escape(letter) for letter in word)
    return re.escape(word)


def _looks_denied(before: list[str]) -> bool:
    """Whether a negative stands right before a title, past words that may stand between it and what it denies or that
    describe the title: "never been a", "not the first", "rather than their". The message then says how to deny it,
    not how to claim it (#383)."""
    words = [_bare(word) for word in (_clause_tokens(before) or [])]
    k = len(words)
    while k and len(words) - k < 6 and (words[k - 1] in DENIED_THROUGH or _inside(words[k - 1])
                                        or (k > 1 and words[k - 1] == "of" and words[k - 2] in TITLE_NOUNS)) and not (
            words[k - 1] in INSTEAD | LACK_WORDS or _title_word(words[k - 1]) in ROLE_NOUNS):
        k -= 1
    if not k:
        return False
    word = words[k - 1]
    return (word in NOT_HELD | LACK_WORDS | {"no", "nor"} or word.endswith("n't")
            or (word == "than" and k > 1 and words[k - 2] == "rather"))


# Words for a lack, which deny what follows them as a negative does: "I lack a nurse manager title" (#473).
LACK_WORDS = {"lack", "lacks", "lacked", "lacking"}


def _fuller(key: tuple[str, ...], known: set[tuple[str, ...]], rows: list[str]) -> str | None:
    """The title on record that a title leaves words out of, where one of them is a word leaving words out keeps, as
    the sources write it: "Deputy VP of Engineering" for "VP of Engineering". None when there's none (#381, #383)."""
    def find(words: tuple[str, ...]) -> str | None:
        pattern = re.compile(r"(?<!\w)" + r"[\s/.\-]+".join(re.escape(word) + r"\w*'?\w*" for word in words) + r"(?!\w)",
                             re.I)
        return next((match.group(0) for row in rows if (match := pattern.search(row))), None)

    for title in sorted(known):
        title = tuple(word.removeprefix(KEPT) for word in title)
        rest = iter(title)
        if title in ORDINARY_TITLES or title == key or not all(word in rest for word in key):
            continue
        written = find(title)
        if written is None and len(title) > 1 and title[0] in KEPT_QUALIFIERS and (after := find(title[1:])):
            # Written after it in the sources, "Firmware Director (Acting)", and named before it here (#381).
            written = f"{title[0].capitalize() if after[:1].isupper() else title[0]} {after}"
        return written or " ".join(title)
    return None


# A letter's sign-off, which ends its prose: everything from it on is the closing.
SIGN_OFF = re.compile(r"^(?:sincerely|best|regards|kind(?:est)? regards|warm(?:est)? regards|warm(?:ly|est)?|warm wishes|"
                      r"thank you|thanks|many thanks|respectfully|yours|very truly|truly|cheers|with thanks|with gratitude|"
                      r"with appreciation|gratefully|cordially|all the best|talk soon|take care|looking forward)\b"
                      r"(?:[^.!?]*|,[^.!?,]*[^\W\d_]\.)$", re.I)
GREETING = re.compile(r"^(?:dear|to|hello|hi|greetings)\b", re.I)
# The most words a letter's sign-off line, or the name under it, has.
SIGN_OFF_WORDS = 6
# The most words in a closing that isn't one of SIGN_OFF's, such as "With thanks for your time and your patience,".
CLOSING_WORDS = 8
# The most lines after the name a letter signs with, such as a title, a phone number and an address.
AFTER_SIGNATURE = 4
# Words of a name that start in lowercase, as in "Ana de la Cruz" or "Ludwig van Beethoven".
NAME_PARTICLES = {"d'", "da", "das", "de", "del", "della", "der", "di", "do", "dos", "du", "e", "el", "al", "bin", "ibn", "la", "le",
                  "ten", "ter", "van", "von", "y"}
# What may come before or after a name and isn't part of it: "Dr. Alex Rivera Jr." is still Alex Rivera.
NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}
NAME_TITLES = {"dr", "mr", "mrs", "ms", "mx", "prof"}


def _signs_like_name(signed: str, any_case: bool = False) -> bool:
    """Whether a line reads as a name, as in "Dana Lee", "A. Rivera" or "Dana Lee, PhD": up to SIGN_OFF_WORDS words of
    letters before any comma, each capitalized or a particle such as "de", and nothing like a sentence. With
    `any_case`, as under a sign-off, a name typed in lowercase, "dana lee", is one too (#430)."""
    words = signed.split(",")[0].split()
    if any_case and words and not words[0][:1].isupper():
        # A name in lowercase ends with no stop and has no word a sentence has: "and for your time." isn't one.
        return (len(words) <= NAME_WORDS_ALONE and re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[-'’ ])*", signed) is not None
                and not any(word in UNNAMED for word in words))
    return 0 < len(words) <= SIGN_OFF_WORDS and all(
        re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[-'’.])*", word) and (word[0].isupper() or word.casefold() in NAME_PARTICLES)
        for word in words)


# Words of a line in lowercase that make it a sentence, not a name typed in lowercase.
UNNAMED = {"and", "or", "but", "the", "a", "an", "for", "to", "of", "with", "in", "on", "at", "by", "my", "your", "our",
           "i", "you", "we", "me", "us", "it", "is", "am", "are", "was", "be", "time", "team", "thanks", "thank", "again"}
# Lines after a letter's last sentence that read as a name and aren't one (#430).
NOT_SIGNED = {"enclosure", "enclosures", "encl", "enc", "attachment", "attachments", "attached", "cc", "bcc", "ps", "p.s",
              "references", "resume", "portfolio", "postscript"}
# A dash before a signature, as in "-- Dana Lee" or "— Dana Lee", which isn't part of the name (#430).
SIGNATURE_DASH = re.compile(r"^(?:-{1,2}|[—–])\s*(?=[^\W\d_])")
# The most words a name after a letter's last sentence has, with no sign-off between them (#430).
NAME_WORDS_ALONE = 4


def _closing(lines: list[str]) -> int | None:
    """Where a letter's last closing is when it isn't one SIGN_OFF knows, as in "Looking forward to meeting you,": a
    short line of its own that ends in a comma, starts a sentence and is followed by a name and little else (#409). The
    first such line near the end, so a title under the name, as in "Staff Engineer,", isn't taken for it. Or the last
    sentence of the letter, ending in a full stop or an exclamation mark, as in "Thank you for your consideration.",
    when only a name follows it and what goes under one, such as an email address, with no sentence or list among them
    (#430)."""
    tail = [i for i, line in enumerate(lines) if line][-(2 + AFTER_SIGNATURE):]
    for at in tail:
        row = lines[at].strip("*_ ")
        after = [line for line in lines[at + 1:] if line]
        if not after or len(after) > 1 + AFTER_SIGNATURE:
            continue
        if re.search(r"[.!]$", row) and not GREETING.match(row):
            name = SIGNATURE_DASH.sub("", after[0].strip("*_ "))
            if (len(name.split()) <= NAME_WORDS_ALONE and _signs_like_name(name) and not re.search(r"[.!?:]$", name.rstrip("."))
                    and name.split()[0].strip(".:").casefold() not in NOT_SIGNED
                    and not any(re.search(r"[.!?]$", line.strip("*_ ")) or re.match(r"[-+*•]\s|\d+[.)]\s|#", line)
                                for line in after[1:])):
                return at
            continue
        if not row.endswith(",") or not row[:1].isupper() or len(row.split()) > CLOSING_WORDS or GREETING.match(row):
            continue
        before = next((line for line in reversed(lines[:at]) if line), "")
        if before and lines[at - 1] and not re.search(r"[.!?:]$", before.strip("*_ ")):
            continue  # A line of prose broken after a comma.
        if _signs_like_name(after[0].strip("*_ ")):
            return at
    return None


# A dash between a sign-off and the name on its line, as in "Warm regards — Dana Lee" or "Kind regards - Dana Lee" (#468).
# A hyphen needs a space before it, so "Okafor-Reyes" splits nothing.
SIGN_OFF_DASH = re.compile(r"\s*[—–]\s*|\s+-{1,2}\s*")


def _dashed_signature(sentence: str) -> str | None:
    """The name after a sign-off and a dash in one sentence, as in "Thank you — Dana Lee", or None (#468)."""
    parts = SIGN_OFF_DASH.split(sentence.strip("*_ "), maxsplit=1)
    if len(parts) < 2:
        return None
    head, name = parts[0].strip("*_ "), " ".join(parts[1].split()).strip("*_ ")
    if (not SIGN_OFF.match(head) or len(head.split()) > SIGN_OFF_WORDS or not name or len(name.split()) > SIGN_OFF_WORDS
            or re.search(r"[@|·]", name)):
        return None
    return name if _signs_like_name(NAME_END.split(name)[0].strip().rstrip("."), True) else None


def signature(text: str) -> str | None:
    """The name a letter signs with: what follows its last sign-off, on that line after a comma ("Best, Alex Rivera")
    or a dash ("Warm regards — Alex Rivera", also as the letter's last sentence), or on the next line with words, or
    None when it has no sign-off or nothing after it reads as a name. A closing SIGN_OFF doesn't know counts when a name
    follows it (see _closing)."""
    lines = [row.strip() for row in text.splitlines()]
    at = next((i for i in range(len(lines) - 1, -1, -1) if SIGN_OFF.match(lines[i].strip("*_ "))
               and len(lines[i].split()) <= SIGN_OFF_WORDS), None)
    known = at is not None
    # A dash after the sign-off on its own line, or in the last sentence of the letter's last line (#468).
    last = next((row for row in reversed(lines) if row), "")
    for sentence in (last, re.split(r"(?<=[.!?])\s+", last)[-1], lines[at] if at is not None else ""):
        dashed = _dashed_signature(sentence) if sentence else None
        if dashed:
            return dashed
    if not known:
        at = _closing(lines)
    if at is None:
        return None
    _, comma, rest = lines[at].partition(",")
    signed = rest if known and comma and rest.strip() else next((row for row in lines[at + 1:] if row), "")
    signed = SIGNATURE_DASH.sub("", " ".join(signed.strip("*_ ").split())).strip("*_ ")
    if not signed or len(signed.split()) > SIGN_OFF_WORDS or re.search(r"^[#@=-]|[@|·]", signed):
        return None
    if (not known or re.search(r"[.!?:]\s|[.!?:]$", signed) or signed[:1].islower()) and not _signs_like_name(signed, known):
        return None  # A sentence, or one broken over lines, not a name. "Dana Lee.", "A. Rivera" and "dana lee" are names.
    return signed


# Where a name ends and what follows it begins: a comma, or a dash with a space before it or no hyphen, so the hyphen of
# "Okafor-Reyes" is part of the name.
NAME_END = re.compile(r",|\s+-{1,2}\s|\s*[—–]")


def _name_words(text: str) -> list[str]:
    # A title after the name, set off by a comma or a dash, as in "Alex Rivera — Principal Firmware Engineer" (#468).
    words = [word.strip(".") for word in NAME_END.split(" ".join(matchable(text).split()).casefold())[0].split()]
    words = [word for word in words if word]
    while len(words) > 1 and words[-1] in NAME_SUFFIXES:
        words.pop()
    while len(words) > 1 and words[0] in NAME_TITLES:
        words.pop(0)
    return words


def signs_as(signed: str, name: str) -> bool:
    """Whether a letter's signature is this name: whole, with letters after it ("Alex Rivera, PhD", "Alex Rivera Jr."),
    or the name's own words in order, from its first: "Alex", "Alex Rivera" for Alex Jordan Rivera, an initial for a
    word ("A. Rivera", "Alex J. Rivera"), and the start of the first word for it ("Alex" for Alexandra). An old name
    after a change has a word the new one hasn't, as "Quenby" isn't "Quenby-Hart", so it's still caught (#409)."""
    said, own = _name_words(signed), _name_words(name)
    if not said or not own:
        return False

    def same(word: str, of: str, first: bool) -> bool:
        return word == of or (len(word) == 1 and of.startswith(word)) or (
            first and len(word) >= 3 and of.startswith(word) and of[len(word):].isalpha())

    if not same(said[0], own[0], True):
        return False
    rest = iter(own[1:])
    return all(any(same(word, of, False) for of in rest) for word in said[1:]) and (
        len(said) == 1 or any(len(word) > 1 for word in said))


# How a draft that keeps your old name is changed, which the draft editor leaves out of what it shows, being Edit.
ELSEWHERE = " with Edit on the job, or Draft again, since Check again doesn't change your drafts"


def signature_error(text: str, name: str, label: str) -> str | None:
    """An error for a letter signed with a name other than yours, most often the one from before a change in Name and
    contact (#387)."""
    signed = signature(text)
    if signed is None or not name.strip() or signs_as(signed, name):
        return None
    # Your name isn't quoted, so the draft editor points only at the signature, not at the "# name" line too (#423).
    return (f"{label} signs off as {signed!r}, but your name is {name}. If that's your name from before you changed it, "
            f"sign it with your name as it is now{ELSEWHERE}.")


def _company_named(company: str, vocab: set[str]) -> re.Pattern[str]:
    """The company's name in a draft: whole in any case, split across lines or not, or its first word alone, written
    as the name writes it, when the sources never use that word. "General" alone isn't General Atomics."""
    words = company.split()
    short = re.escape(words[0]) if len(words) > 1 and len(words[0]) >= 3 and words[0].lower() not in vocab else ""
    whole = r"\s+".join(re.escape(word) for word in words)
    return re.compile(rf"(?<!\w)(?:(?i:{whole}){'|' + short if short else ''})(?!\w)")


# What says you've used a thing, right before it: "I have used", "I've often worked with". "I would like to use" isn't it.
_USES = (r"\b(?:I|[Ww]e)(?:['’]ve|[ \t\n]+have)?[ \t\n]+(?:(?!not\b|never\b)[a-z]+[ \t\n]+)?(?:use[ds]?|r[au]n|operated?|deployed|administered|"
         r"maintained|programmed|built[ \t\n]+on|work(?:ed)?[ \t\n]+(?:with|on))[ \t\n]+")


def _company_in_body(body: str, company: str, label: str, vocab: set[str], sources: str) -> list[str]:
    """A warning for each sentence of a letter's body that names the company it's sent to. Its greeting, first
    paragraph and last paragraph may name it, but not as a thing you've used (#751); between them it can read as a claim of
    work there or on its products.
    The name counts split across lines, or cut to its first word when the sources never use that word."""
    if not company.strip():
        return []
    blocks = [block.strip() for block in re.split(r"\n[ \t]*\n", body) if block.strip()]
    prose = []
    for block in blocks:
        if SIGN_OFF.match(block):
            break
        if block.startswith(("#", "@", "= ")) or GREETING.match(block) or DATE_LINE.fullmatch(block):
            continue
        prose.append(block)
    named = _company_named(company, vocab)
    if named.search(sources):
        return []  # The candidate's own history names it: a former employer, or a product they used.
    warnings = []
    using = re.compile(_USES + rf"(?:(?:the|an?|your|their|some|several)[ \t\n]+)?(?:{named.pattern})")
    for block in dict.fromkeys([*prose[:1], *prose[-1:]]):
        for sentence in re.split(r"(?<=[.!?])\s+", block):
            if using.search(sentence):
                warnings.append(f"{label} may say you've used {company.strip()}'s own product in {' '.join(sentence.split())[:120]!r}, "
                                "which your sources don't name. If you have, add it to your fact bank; if not, take it out.")
    for block in prose[1:-1]:
        for sentence in re.split(r"(?<=[.!?])\s+", block):
            if named.search(sentence):
                warnings.append(f"{label} names {company.strip()} outside its opening and closing paragraphs, where it can "
                                f"read as your own experience: {' '.join(sentence.split())[:120]!r}")
    return warnings


# A number in the sources vouches for a draft's number wherever it stands, so "2 MSc theses" approves "Lead author of 2
# papers". The assay binds a number to the fact it cites only once facts have ids (#261), so a number the sources give
# only beside other words is warned about here, never blocked, and so is sole credit for an amount they say was shared
# (#568). The words a counted run stops at: what joins it to the rest of its sentence, and what says what it did.
COUNT_STOP = frozenset({
    "a", "an", "the", "of", "in", "on", "at", "for", "from", "to", "by", "with", "over", "across", "into", "per", "and",
    "or", "but", "as", "than", "through", "during", "within", "under", "about", "via", "after", "before", "since", "each",
    "every", "were", "was", "are", "is", "be", "been", "have", "had", "has", "who", "which", "that", "this", "these",
    "those", "their", "my", "our", "his", "her", "its", "i", "we", "they", "it", "so", "while", "until", "when", "out",
    "up", "more", "less", "fewer", "times", "x", "onto", "toward", "towards", "against", "around", "among", "between",
    "behind", "beyond", "without", "like", "near", "off", "upon", "throughout", "plus", "including", "both", "all", "only",
    "then", "now", "too", "also", "again", "other", "others", "such", "instead"})
# The words right after a number, through a hyphen or spaces, as in "2 MSc theses" or "a 3-year grant".
COUNT_RUN = re.compile(r"(?:-|[ \t]+)([A-Za-z][\w'’-]*(?:[ \t]+[A-Za-z][\w'’-]*){0,3})")
# A verb that gives the writer sole credit for what follows: "Secured $450K", "Won a grant of $450K", "Led a $90K study".
SOLE_CREDIT = re.compile(r"\b(secured|secure|securing|won|win|winning|awarded|raised|raise|raising|led|lead|leading)\b",
                         re.I)
# Words in a sentence that share the credit, in a draft or a source: "Co-wrote", "Helped secure", "Contributed to",
# "jointly", "the lab director was PI", "led by", "with the director as PI".
SHARED = re.compile(
    r"\bco-?(?:wrote|written|write|writing|authored|author|led|lead|leading|pi|investigator|applicant|"
    r"founded|supervised|managed|organized|developed|ran)\b|\bco-[a-z]+|\bcontribut\w*|\bhelp(?:ed|ing|s)?\b|"
    r"\bassist\w*|\bsupport(?:ed|ing)\b|\bjointly\b|\bshared\b|\bas part of\b|\bled by\b|\balongside\b|"
    r"(?<![\w’'-])(?!I\b)[\w’'-]+\s+(?:was|were|served as)\s+(?:the\s+|our\s+)?(?:pi|principal investigator|lead(?: author| applicant)?|"
    r"first author|project lead)\b|\bwith\b[^.;]{0,60}?\bas\s+(?:the\s+)?(?:pi|lead|principal investigator)\b|"
    r"\b(?:pi|lead)\s+was\b", re.I)


def _stem(word: str) -> str:
    """A word as a count's noun is compared: in lowercase, with a possessive and a plural ending off."""
    word = re.sub(r"['’]s?$", "", word.lower())
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ses", "xes", "ches", "shes")):
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


# Verbs a fact often opens with whose past isn't the verb with an ending.
PAST = {"built": "build", "led": "lead", "wrote": "write", "written": "write", "ran": "run", "made": "make", "taught": "teach",
        "brought": "bring", "took": "take", "taken": "take", "gave": "give", "given": "give", "held": "hold", "grew": "grow",
        "grown": "grow", "drove": "drive", "driven": "drive", "chose": "choose", "chosen": "choose", "sold": "sell", "won": "win",
        "found": "find", "oversaw": "oversee", "overseen": "oversee", "began": "begin", "kept": "keep", "spoke": "speak",
        "did": "do", "done": "do", "got": "get", "bought": "buy", "sped": "speed"}


@functools.lru_cache(maxsize=4096)
def _root(word: str) -> str:
    """A word without its ending, so "built", "building" and "build" are one, and "managed" and "managing"."""
    word = word.lower().replace("’", "'")
    word = PAST.get(word, word)
    if len(word) > 4 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 3 and word.endswith("ed"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    word = word[:-1] if len(word) > 3 and word.endswith("e") else word
    return word[:-1] + "i" if word.endswith("y") else word


def _same_noun(one: str, other: str) -> bool:
    """Whether two stems name the same thing, allowing for an irregular plural: "thes" for "theses" and "thesis"."""
    return one == other or (min(len(one), len(other)) >= 4 and (one.startswith(other) or other.startswith(one)))


def _count_noun(sentence: str, end: int) -> str:
    """The noun a number counts, in the words right after it: the last of a run that stops at a word that joins it to
    the rest of the sentence, or says what was done, as "co-supervised" does in "2 MSc theses co-supervised". "" when
    there's none, as after "$450K in" or "2 were promoted"."""
    run = COUNT_RUN.match(sentence, end)
    if run is None:
        return ""
    if run.group(0).startswith("-"):
        # A number joined to its noun, as in "a 3-year grant", counts that noun.
        hyphened = run.group(1).split()[0]
        return hyphened if len(hyphened) >= 3 and hyphened.lower() not in COUNT_STOP else ""
    head = ""
    words = run.group(1).split()
    for i, word in enumerate(words):
        if word.lower() in units.OFTEN:
            continue  # "2 TB daily" counts no "daily" (#698).
        if word.lower() == "down" and (i or words[1:2] in (["to"], ["from"])):
            break  # "42 s down to 9 s" counts no "down", and "12 down payments" does count payments.
        if word.lower() in COUNT_STOP or (i and re.search(r"(?:ed|ing)$", word.lower())):
            break
        head = word
        # A plural ends the noun: "3 directors check every week" counts directors.
        if re.search(r"[^s]s$", word.lower()) and not word.lower().endswith("ics"):
            break
    return head if len(head) >= 3 and not head.isupper() or len(head) >= 2 and head.isupper() else ""


def _labelled(sentence: str, start: int, opening: int) -> bool:
    """Whether the number at `start` is part of a name, as a standard's or a model's is: right after a word in capitals
    or with a digit in it, or a capitalized word that doesn't open the sentence ("ISO 26262", "the Model 3"). `opening`
    is where the sentence's first word starts. Only the word before is read, so a long line costs no more per number."""
    before = re.search(r"(\S+)\s*$", sentence[max(opening, start - 60):start])
    if before is None:
        return False
    word = before.group(1).strip("\"'“”‘’(")
    if ((ranged := re.fullmatch(r"(\d{1,3})[-–]", word)) and (to := re.match(r"\d{1,3}\b", sentence[start:start + 4])) and int(ranged[1]) < int(to[0])
            and re.fullmatch(rf"\w[\w'’-]*s|{_PEOPLE}", _count_noun(sentence, start + to.end()))):
        return _labelled(sentence, before.start(1) + max(opening, start - 60), opening)  # "5-11 engineers" counts to 11 (#915).
    first = max(opening, start - 60) + before.start(1) <= opening
    return bool(re.fullmatch(r"[A-Z][A-Z0-9-]+|\S*\d\S*", word) or (not first and re.fullmatch(r"[A-Z][a-z]+", word)))


# #905: a date's day and month measure nothing, so "(confirmed 2026-11-06)" backs no 11 and no 6. A day with no year is one
# unless what follows reads as things counted: "May 5 engineers joined" counts engineers.
_NOT_COUNTED = r"(?![\w%]|[.,]\d)(?!\s+[a-z][\w'’-]*s\b)"
# Nor is "In March 11 staff joined", whose plural doesn't end in s. "On March 11 staff joined" is a day (#915).
_PEOPLE = r"(?:staff|people|men|women|children|personnel|faculty|crew)\b"
_DAY_OF = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
IN_DATE = re.compile(
    rf"\b(?:19|20)\d\d-\d\d(?:-\d\d)?(?!\d)|\b\d{{1,2}}/(?:\d{{1,2}}/)?(?:19|20)\d\d\b"
    rf"|\b(?!(?<=\b[Ii]n\s){_MONTH}\s+\d{{1,2}}\s+{_PEOPLE}){_MONTH}\s+{_DAY_OF}(?:\s?[-–]\s?{_DAY_OF})?(?:,?\s+(?:19|20)\d\d\b|{_NOT_COUNTED})"
    rf"|(?<![\w.,$€£]){_DAY_OF}\s+(?:of\s+)?{_MONTH}(?:,?\s+(?:19|20)\d\d\b|{_NOT_COUNTED})")
# A small number in words is the same number in digits: "seven months" backs "7 months".
_ONES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_WORD_VALUES = {word: at for at, word in enumerate(
    (*_ONES, "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"), 1)
    } | {"dozen": 12, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
# "One" counts nothing where it stands for a person or a thing: "no one", "one of the", "one-on-one".
IN_WORDS = re.compile(
    rf"(?<!\bno )(?<!\bany )(?<!\bevery )(?<!\beach )(?<!-)\b(?!one(?:\s+of\b|-on-|\s+(?:who|another)\b))"
    rf"(?:(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[- ]({'|'.join(_ONES)})|({'|'.join(_WORD_VALUES)}))\b", re.I)


# A stretch of time as a timeline gives it, "Mar 2017 – Nov 2026": its months, where it names them, and its years.
TIMELINE = re.compile(rf"(?:\b({_MONTH})\s+)?\b((?:19|20)\d\d)\s*(?:-|–|—|to)\s*(?:({_MONTH})\s+)?((?:19|20)\d\d)\b")


def _undated(sentence: str) -> tuple[list[Quantity], list[Quantity]]:
    """The quantities a sentence states, as (those outside its dates, those that are part of one)."""
    dates = [m.span() for m in IN_DATE.finditer(sentence)]
    out: list[Quantity] = []
    dated: list[Quantity] = []
    at = 0
    for q in number_quantities(sentence):
        while at < len(dates) and dates[at][1] <= q.start:
            at += 1
        (dated if at < len(dates) and dates[at][0] <= q.start else out).append(q)
    return out, dated


def _worded(sentence: str) -> frozenset[str]:
    """The numbers a sentence gives in words, as their digits: "7" for "seven months"."""
    return frozenset(str(_WORD_VALUES[m[1].lower()] + _WORD_VALUES[m[2].lower()] if m[1] else _WORD_VALUES[m[3].lower()])
                     for m in IN_WORDS.finditer(sentence))


@functools.lru_cache(maxsize=16)
def _source_dates(sources: str) -> tuple[frozenset[str], frozenset[tuple[str, int]]]:
    """What the sources' dates hold, as (the numbers in them, the lengths their timelines give, in years and months). A
    timeline "2017 – 2026" backs "9 years", counted either way, and so does its start to the last one's end."""
    dated: set[str] = set()
    spans: list[tuple[int, int | None, int, int | None]] = []
    for row in sources.splitlines():
        dated.update(q.value for q in _undated(row)[1] if q.kind == "number")
        spans += [(int(m[2]), _month_number(m[1], 1) if m[1] else None, int(m[4]), _month_number(m[3], 1) if m[3] else None)
                  for m in TIMELINE.finditer(row)]
    lengths: set[tuple[str, int]] = set()
    for start, month, end, to in spans:
        if month and to:
            months = (end - start) * 12 + to - month
            lengths |= {("month", months), ("month", months + 1), ("year", months // 12), ("year", -(-(months + 1) // 12))}
        else:
            lengths |= {("year", end - start + more) for more in (-1, 0, 1)}
    return frozenset(dated), frozenset(lengths)


@functools.lru_cache(maxsize=1024)
def _quote_words(text: str) -> frozenset[str]:
    return frozenset(_stem(word) for word in re.findall(r"[A-Za-z][\w'’-]*", text) if word.lower() not in COUNT_STOP)


def _nearest(sentence: str, quotes: Iterable[str]) -> list[str]:
    """Source sentences to quote beside a draft's, the one that shares the most words with it first."""
    own = _quote_words(sentence)
    return sorted(quotes, key=lambda quote: -len(own & _quote_words(quote)))


@functools.lru_cache(maxsize=16)
def _source_counts(sources: str) -> tuple[tuple[str, frozenset[str], frozenset[str], frozenset[str], frozenset[str]], ...]:
    """Each sentence of the sources that states a number outside a date, as (the sentence, the numbers it states, the
    stems of its words, the numbers it says were shared, the numbers it gives in words). A sentence, not a line, so a
    paragraph of a master cover letter doesn't lend one sentence's nouns to the numbers of another. The same sentence
    in two sources, as in the fact bank and the master resume, with a full stop or without, is kept once (round 3's
    QA). A number is shared where its own clause says so, and doesn't give the credit by a verb before it: "Led the
    migration of 1,400 robots; supported the rota" doesn't share the 1,400 (round 3's adversarial review)."""
    found: dict[str, tuple[str, frozenset[str], frozenset[str], frozenset[str], frozenset[str]]] = {}
    for row in sources.splitlines():
        for sentence in _sentences(row):
            numbers = [q for q in _undated(sentence)[0] if q.kind == "number"]
            worded = _worded(sentence)
            if not numbers and not worded:
                continue
            said = re.sub(r"^[\s>*+-]*|\*\*", "", sentence).strip()
            key = " ".join(said.rstrip(" .;:!?").split()).casefold()
            if key in found:
                continue
            bounds = [0, *(m.end() for m in re.finditer(r"[;:]", sentence)), len(sentence) + 1]
            shared = set()
            told: dict[int, tuple[bool, int]] = {}  # Whether each clause shares, and where its first verb of credit ends: read once (#915).
            for q in numbers:
                k = bisect.bisect_right(bounds, q.start) - 1
                if k not in told:
                    clause = sentence[bounds[k]:bounds[k + 1]]
                    credit = SOLE_CREDIT.search(clause)
                    told[k] = SHARED.search(clause) is not None, bounds[k] + credit.end() if credit else len(sentence) + 1
                if told[k][0] and told[k][1] > q.start:
                    shared.add(q.value)
            found[key] = (said, frozenset(q.value for q in numbers),
                          frozenset(_stem(word) for word in re.findall(r"[A-Za-z][\w'’-]*", sentence)), frozenset(shared), worded)
    return tuple(found.values())


def _quoted_at(sentence: str, value: str, limit: int = 160) -> str:
    """A source sentence as a warning quotes it: whole when it's short, or the words around the number it's quoted for,
    never cut inside that number (round 3's QA)."""
    if len(sentence) <= limit:
        return sentence
    at = next((q for q in _undated(sentence)[0] if q.value == value), None)
    if at is None:
        return sentence[:limit].rsplit(" ", 1)[0] + "…"
    start = max(0, at.start - limit // 2)
    end = min(len(sentence), start + limit)
    start = max(0, end - limit)
    piece = sentence[start:end]
    if start:
        piece = "…" + piece.split(" ", 1)[-1]
    if end < len(sentence):
        piece = piece.rsplit(" ", 1)[0] + "…"
    return piece


def _distinct_quotes(quotes: list[str]) -> list[str]:
    """The quotes, in order, less any another holds word for word, as where the master resume repeats a fact bank's
    line with more after it (round 4's QA, bug 12)."""
    folded = [" ".join(quote.lower().rstrip(".…").split()) for quote in quotes]
    return [quote for i, quote in enumerate(quotes)
            if not any(j != i and folded[i] in other and (folded[i] != other or j < i) for j, other in enumerate(folded))]


# #595: a percentage, or a count with no noun after it, says what it measures in the words around it: "cutting test time
# by 40%", "a 40% drop in overshoot", "40% fewer failures", "test time down 40%". Those words are held to the source
# lines that give the number. Where the line doesn't plainly say, its whole sentence is, so a true restatement is let be.
# What says that a thing changed. "Down" and "up" say so only right before the number.
MEASURE_CHANGED = re.compile(
    r"cut(?:s|ting)?|reduc(?:e|es|ed|ing)|improv(?:e|es|ed|ing)|increas(?:e|es|ed|ing)|decreas(?:e|es|ed|ing)|boost(?:s|ed|ing)?|"
    r"rais(?:e|es|ed|ing)|lower(?:s|ed|ing)|gr(?:ew|ow|ows|own|owing)|shr[aiu]nk(?:s|ing)?|slash(?:es|ed|ing)?|"
    r"trim(?:s|med|ming)?|lift(?:s|ed|ing)?|sped|speed(?:s|ing)|accelerat(?:e|es|ed|ing)|drop(?:s|ped|ping)?|"
    r"f[ae]ll(?:s|en|ing)?|r[io]s(?:e|es|en|ing)|climb(?:s|ed|ing)?|jump(?:s|ed|ing)?|sav(?:e|es|ed|ing)|ma(?:de|ke|kes|king)|"
    r"br(?:ought|ing|ings|inging)|t(?:ook|ake|akes|aking)|drove|driving|reach(?:es|ed|ing)?|expand(?:s|ed|ing)?|"
    r"optimi[sz](?:e|es|ed|ing)|enhanc(?:e|es|ed|ing)|minimi[sz](?:e|es|ed|ing)|shorten(?:s|ed|ing)?|shav(?:e|es|ed|ing)|"
    r"tighten(?:s|ed|ing)?|went|g(?:o|oes|oing)|c(?:ame|ome|omes|oming)|got|down|up", re.I)
CHANGE_NOUN = re.compile(r"(?:reduction|drop|decrease|increase|improvement|gain|cut|saving|boost|decline|fall|rise|jump|lift|"
                         r"growth|speed-?up|uplift|change)s?", re.I)
MEASURE_COMPARED = re.compile(r"(?:few|fast|quick|high|low|small|short|cheap|slow|smooth|long|great|larg|light|clean|strong|tight|"
                      r"earli|soon|quiet|cool|steadi)i?er|less|more|better|worse", re.I)
# Words that name nothing measured, beside COUNT_STOP and the words above: "time" alone, how much, and who.
UNMEASURED = COUNT_STOP | frozenset({
    "time", "rate", "level", "amount", "number", "total", "average", "mean", "median", "overall", "result", "there", "us",
    "me", "you", "he", "she", "not", "no", "how", "what", "where", "around", "almost", "another", "further", "even",
    "just", "some", "any", "did", "do", "does", "work", "worked", "working", "using", "used", "use", "help", "helped",
    "helping", "achieved", "achieving", "delivered", "delivering", "saw", "year", "month", "week", "day", "hour",
    "percent", "percentage", "point", "old", "new", "previous", "prior", "same", "since", "thanks", "back", "off", "below",
    "above", "well", "much", "very", "still", "already", "being", "own", "every", "one", "two", "both", "because", "if"})
NOT_ADVERBS = frozenset({"assembly", "supply", "family", "reply", "anomaly", "ally"})
# A clause ends at one of these: a comma or bracket, not the comma inside 1,400, or a dash with spaces.
MEASURE_BREAK = re.compile(r"[,:](?=\s|$)|[;()\[\]|]|\s[-–—]+\s|—")
# Where words after a number, or what it measures, go on to how, when or beside what: no part of what's measured.
MEASURE_ENDS = frozenset({
    "on", "at", "across", "during", "by", "with", "after", "through", "via", "using", "while", "for", "over", "from",
    "and", "or", "but", "under", "within", "between", "since", "thanks", "when", "than", "in", "as", "which", "that",
    "without", "because", "against", "compared", "versus"})
# Where or beside what something was measured, as "on the test line" says: not what was.
MEASURED_AT = re.compile(r"\b(?:on|at|across|over|in|under|within|during|against)\s+(?:the|a|an|our|my|its|their|each|every|all)\s+"
                         r"[\w'’-]+(?:\s+(?!(?:by|from|to|fell|falling|rose|down|was|is|of)\b)[\w'’-]+){0,3}", re.I)
# How far from a number its words are read, so a long line costs no more per number.
MEASURE_REACH = 160
# A word right before a number that makes it a label, as in "phase 3" or "version 2".
NUMBER_LABEL = re.compile(r"\b(?:phases?|versions?|levels?|steps?|tiers?|grades?|class|rounds?|parts?|sections?|chapters?|sprints?|"
                          r"gen|generation|numbers?|no\.|types?|quarters?|days?|weeks?|stages?|top|python|v)\s*$", re.I)
_MEASURE_WORD = re.compile(r"[A-Za-z][\w'’-]*")
# An amount beside the one that's read says nothing of what either measures: "from 42 seconds to 9 seconds".
_MEASURE_AMOUNT = re.compile(rf"\d[\d,.]*{units.UNIT.pattern}")


def _measure_stems(words: Iterable[str], source: bool = False) -> frozenset[str]:
    """The stems of the words that could name what's measured. A hyphenated word counts whole and by its parts, but in a
    draft one with a joining word inside it, as "hardware-in-the-loop", only whole: its "loop" is no velocity loop."""
    found = set()
    for word in words:
        parts = [part for part in word.split("-") if part]
        joined = len(parts) > 2 and any(part.lower() in COUNT_STOP for part in parts[1:-1])
        for piece in ["".join(parts), *(parts if len(parts) > 1 and (source or not joined) else ())]:
            low, stem = piece.lower(), _stem(piece)
            if (len(piece) < 3 and not (len(piece) == 2 and piece.isupper()) or low in UNMEASURED or stem in UNMEASURED
                    or low.endswith("ly") and low not in NOT_ADVERBS
                    or MEASURE_CHANGED.fullmatch(low) or CHANGE_NOUN.fullmatch(low) or MEASURE_COMPARED.fullmatch(low)):
                continue
            found.add(re.sub(r"(?:ing|ed|er|e)$", "", stem) if len(stem) > 5 else stem)
    return frozenset(found)


def _measured(sentence: str, start: int, end: int) -> tuple[frozenset[str], str, bool]:
    """What the number at sentence[start:end] is plainly said to measure, as (the stems of its words, the words, whether
    they stand before the number), or nothing where the line doesn't say so in its own clause."""
    behind = _MEASURE_AMOUNT.sub(lambda m: " " * len(m.group(0)), sentence[max(0, start - MEASURE_REACH):start])
    ahead = sentence[end:end + MEASURE_REACH]
    cuts = list(MEASURE_BREAK.finditer(behind))
    behind = behind[cuts[-1].end():] if cuts else behind
    # After another number and "and", a second thing is measured: "cut overshoot 40% and test time by 35%".
    second = list(re.finditer(r"\d\S*\s+and\s", behind))
    behind = behind[second[-1].end():] if second else behind
    cut = MEASURE_BREAK.search(ahead)
    ahead = ahead[:cut.start()] if cut else ahead

    def named(text: str, before: bool) -> tuple[frozenset[str], str, bool]:
        # Where it was measured is no part of it, unless nothing else is said.
        bare = MEASURED_AT.sub(lambda m: " " * len(m.group(0)), text)
        stems = _measure_stems(_MEASURE_WORD.findall(bare))
        if not stems:
            bare, stems = text, _measure_stems(_MEASURE_WORD.findall(text))
        kept = [m for m in _MEASURE_WORD.finditer(bare)
                if m.group(0).lower() not in COUNT_STOP - {"times"} and (len(m.group(0)) > 2 or m.group(0).isupper())
                and not re.fullmatch(r"(?:almost|\w{3,}ly|around|over|from)", m.group(0), re.I)]
        return stems, " ".join(text[kept[0].start():kept[-1].end()].split())[:80] if kept else "", before

    def up_to(words: list[re.Match[str]]) -> str:
        """The text of the words after the number, as far as one that goes on to how, when or beside what."""
        stop = next((m.start() for m in words if m.group(0).lower() in MEASURE_ENDS), len(ahead))
        return ahead[words[0].start():stop] if words else ""

    nothing = (frozenset[str](), "", False)
    after = list(_MEASURE_WORD.finditer(ahead))[:14]
    for at, word in enumerate(after[:4]):
        if word.group(0).lower() in MEASURE_ENDS or word.group(0).lower() == "of":
            break
        if at == 0 and MEASURE_COMPARED.fullmatch(word.group(0)):
            # "40% fewer failures", "40% faster builds". With nothing after it, "made builds 40% faster" says it before.
            found = named(up_to(after[1:]), False)
            if found[0]:
                return found
            break
        if CHANGE_NOUN.fullmatch(word.group(0)):
            if at:  # "a 40% test time reduction"
                return named(ahead[:word.start()], False)
            if len(after) > 1 and after[1].group(0).lower() in ("in", "of", "to", "for"):
                return named(up_to(after[2:]), False)
            return nothing  # "A 40% improvement" on what the sentence says.
    before = list(_MEASURE_WORD.finditer(behind))
    verbs = [at for at, m in enumerate(before) if MEASURE_CHANGED.fullmatch(m.group(0)) and (
        m.group(0).lower() not in ("up", "down") or all(w.group(0).lower() in UNMEASURED for w in before[at + 1:]))]
    if verbs:
        found = named(behind[before[verbs[-1]].end():], True)
        if found[0]:
            return found
        if any(m.group(0).lower() in ("it", "this", "that", "them", "these", "those") for m in before[verbs[-1] + 1:]):
            return nothing  # "Reduced it by 40%" says what elsewhere.
        # "Test time fell by 40%": it stands before the verb, back to the verb before that.
        opening = before[verbs[-2]].end() if len(verbs) > 1 else 0
        found = named(behind[opening:before[verbs[-1]].start()], True)
        if found[0]:
            return found
        saved = re.match(r"sav", before[verbs[-1]].group(0), re.I)
        if len(after) > 1 and after[0].group(0).lower() in (("of", "off", "from", "on", "in") if saved else ("of", "off")):
            return named(up_to(after[1:]), False)
    elif second:
        return named(behind, True)
    return nothing


@functools.lru_cache(maxsize=16)
def _source_measures(sources: str) -> dict[tuple[str, str], tuple[tuple[str, frozenset[str]], ...]]:
    """For each percentage and count the sources state, the sentences that state it, as (the sentence, the stems of its
    words). Where one plainly says what it measured, where it was measured isn't among them: "cut belt start-up overshoot
    about 40% on the test line" gives no 40% for a test."""
    found: dict[tuple[str, str], dict[str, tuple[str, frozenset[str]]]] = {}
    for row in sources.splitlines():
        for sentence in _sentences(row):
            quantities = [q for q in _undated(sentence)[0] if q.kind in ("percent", "number")]
            if not quantities:
                continue
            said = re.sub(r"^[\s>*+-]*|\*\*", "", sentence).strip()
            key = " ".join(said.rstrip(" .;:!?").split()).casefold()
            whole = None
            for q in quantities:
                held = found.setdefault((q.kind, q.value), {})
                if key in held:
                    continue
                _stems, _words, before = _measured(sentence, q.start, q.end)
                place = MEASURED_AT.match(sentence, q.end + 1) if before else None
                if place:
                    stems = _measure_stems(_MEASURE_WORD.findall(sentence[:q.end] + " " + sentence[place.end():]), source=True)
                else:
                    whole = whole or _measure_stems(_MEASURE_WORD.findall(sentence), source=True)
                    stems = whole
                held[key] = (said, stems)
    return {key: tuple(held.values()) for key, held in found.items()}


# How long a record was kept, which facts call its retention: "Kept logs for 30 days" (#734).
_KEPT_FOR = re.compile(r"\b(?:kept|keep(?:s|ing)?|retain(?:s|ed|ing)?|stor(?:e|es|ed|ing)|archiv(?:e|es|ed|ing))\s+(?:[\w'’-]+\s+){0,3}?"
                       r"(?:data|logs?|records?|backups?|files?|recordings?|footage|telemetry|messages|history)\s+for\s+"
                       r"(?:(?:up\s+to|at\s+least|about)\s+)?\Z", re.I)


class _Elsewhere:
    """Judges what the numbers of one sentence of a draft measure (#595). What the whole sentence names is read once, and
    held to each value's source lines once, so a long line of numbers costs no more per number."""

    def __init__(self, label: str, sentence: str, row: str) -> None:
        self.label, self.sentence, self.row = label, sentence, row
        self.whole: frozenset[str] | None = None
        self.judged: dict[tuple[str, str], bool] = {}
        self.said: set[tuple[str, tuple[str, ...]]] = set()

    def _shared(self, kind: str, value: str, held: tuple[tuple[str, frozenset[str]], ...]) -> bool:
        """Whether the sentence as a whole shares a word with a source line that gives the number. One that names nothing,
        in a row that doesn't either, is let be for a bare number, but not for an amount, as "Saved 42 days" (#718)."""
        if self.whole is None:
            self.whole = (_measure_stems(_MEASURE_WORD.findall(_MEASURE_AMOUNT.sub(" ", MEASURED_AT.sub(" ", self.sentence))))
                          or _measure_stems(_MEASURE_WORD.findall(_MEASURE_AMOUNT.sub(" ", self.row))))
        if (kind, value) not in self.judged:
            self.judged[kind, value] = _shares(self.whole, held) if self.whole else kind != "amount"
        return self.judged[kind, value]

    def warning(self, kind: str, value: str, written: str, start: int, end: int,
                held: tuple[tuple[str, frozenset[str]], ...]) -> str | None:
        """The warning for the number at sentence[start:end] when no source sentence that gives it shares a word with what
        the draft says it measures, or with the whole sentence where it doesn't plainly say."""
        stems, words, _before = _measured(self.sentence, start, end)
        if _shares(stems, held) if stems else self._shared(kind, value, held):
            return None
        if any("retention" in others for _said, others in held) and _KEPT_FOR.search(self.sentence[max(0, start - MEASURE_REACH):start]):
            return None
        told = (words if stems else "", tuple(quote for quote, _stems in held))
        if told in self.said:
            return None  # "Cut test time from 42 s to 9 s" is one thing to look at.
        self.said.add(told)
        measured = f" for {words!r}" if stems and words else ""
        # A master resume's line that says a fact again in nearly its words isn't quoted beside it.
        quoted: list[tuple[str, frozenset[str]]] = []
        named_by = dict(held)
        for source in _nearest(self.sentence, named_by):
            named = named_by[source]
            if not any(len(named & other) * 4 >= len(named | other) * 3 for _quote, other in quoted):
                quoted.append((_quoted_at(source, value), named))
        said = ", ".join(repr(quote) for quote in _distinct_quotes([quote for quote, _named in quoted])[:3])
        line = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", self.sentence[:400]).split())[:160]
        return (f"{self.label} gives {written}{measured} in {line!r}, but your sources give {written} only for something else: "
                f"{said}. If {f'{written} is true of {words}' if stems and words else 'the line is true'}, add it to your fact "
                "bank; if not, change the line.")


def _shares(stems: frozenset[str], held: tuple[tuple[str, frozenset[str]], ...]) -> bool:
    return any(_same_noun(stem, other) for _said, others in held for other in others for stem in stems)


@functools.lru_cache(maxsize=16)
def _source_units(sources: str) -> tuple[dict[str, tuple[tuple[units.Amount, str], ...]], tuple[tuple[units.Amount, str], ...]]:
    """What the sources give with a unit, each amount with its sentence, as (those of each number, every one)."""
    found: dict[str, list[tuple[units.Amount, str]]] = {}
    held: list[tuple[units.Amount, str]] = []
    for row in sources.splitlines():
        for sentence in _sentences(row):
            quantities = _undated(sentence)[0]
            amounts = units.read(sentence, quantities)
            every = [*amounts.values(), *units.in_words(sentence)]
            said = re.sub(r"^[\s>*+-]*|\*\*", "", sentence).strip() if every else ""
            for q in quantities:
                if q.kind == "number" and q.start in amounts:
                    found.setdefault(q.value, []).append((amounts[q.start], said))
            held += [(amount, said) for amount in every]
    return {value: tuple(given) for value, given in found.items()}, tuple(dict.fromkeys(held))


def _other_units(amount: units.Amount, value: str, sources: str) -> list[tuple[units.Amount, str]] | None:
    """What the sources give a draft's number with, where that's never this unit and the amount is nowhere in them in
    another: "42 s" for a draft's 42 ms, as (the amount, its sentence). None when they hold the amount, and nothing when
    they give the number no unit to go by. One of the same kind, a time for a time, is told before any other."""
    given, held = _source_units(sources)
    # "3 shifts a week" is no other unit for "3 years": how often a thing happened is held only to how often one did.
    against = [entry for entry in given.get(value, ()) if amount.named and entry[0].named or units.same_kind(amount, entry[0])]
    if any(units.same(amount, other) for other, _said in held):
        return None
    return [entry for entry in against if units.same_kind(amount, entry[0])] or against


def _given_as(amount: units.Amount, value: str, sources: str) -> list[units.Amount]:
    """This amount as the sources give it with this number, whether or not the unit is spelled the same way."""
    return [other for other, _said in _source_units(sources)[0].get(value, ()) if units.same(amount, other)]


def _amount_told(amount: units.Amount, sources: str) -> tuple[tuple[str, frozenset[str]], ...]:
    """The source sentences that give this amount, in any unit, as (the sentence, the stems of its words)."""
    return _told_of(amount._replace(text="", end=0), sources)  # Wherever it stands, so it's looked up once.


@functools.lru_cache(maxsize=256)
def _told_of(amount: units.Amount, sources: str) -> tuple[tuple[str, frozenset[str]], ...]:
    said = dict.fromkeys(said for other, said in _source_units(sources)[1] if units.same(amount, other))
    return tuple((sentence, _measure_stems(_MEASURE_WORD.findall(sentence), source=True)) for sentence in said)


# "By 42 s" says how much a thing changed, and "from 42 s to 9 s" what it was before and after.
CHANGED_BY = re.compile(r"\bby\s+(?:(?:about|around|almost|nearly|roughly|over|some|just)\s+)?$", re.I)
BEFORE_OR_AFTER = re.compile(r"\b(?:from|to|below|under)\s+(?:(?:about|around|almost|nearly|roughly|over|just|only)\s+)?$", re.I)


@functools.lru_cache(maxsize=256)
def _never_the_change(amount: units.Amount, sentences: tuple[str, ...]) -> bool:
    """Whether every source sentence that gives this amount gives it as what a thing was before or after it changed, and
    never as the difference: a cut from 12 weeks to 6 is one of 6."""
    for sentence in sentences:
        given = units.read(sentence, number_quantities(sentence))
        if any(units.same(amount, other) and not BEFORE_OR_AFTER.search(sentence, max(0, start - 24), start)
               for start, other in given.items()) or units.in_words(sentence):
            return False
        numbers = [other._replace(number=abs(one.number - other.number)) for one, other in itertools.pairwise(given.values())]
        if any(units.same(amount, other) for other in numbers):
            return False
    return True


def _unit_warnings(wrong: list[tuple[str, str, list[tuple[units.Amount, str]]]], sentence: str, label: str) -> list[str]:
    """The warnings for the numbers of one sentence in another unit than its sources', each as (the draft's amount, the
    number's value, what the sources give). Those of one fact, "from 42 ms to 9 ms", are one thing to look at (#261)."""
    told: dict[tuple[str, ...], tuple[list[str], list[units.Amount]]] = {}
    for written, value, against in wrong:
        quotes = tuple(_distinct_quotes([_quoted_at(said, value) for said in dict.fromkeys(said for _amount, said in against)])[:3])
        drafts, facts = told.setdefault(quotes, ([], []))
        drafts.append(written)
        for amount, _said in against:
            if not any(units.same(amount, other) for other in facts):  # "42 s" and "42 seconds" are said once.
                facts.append(amount)

    def listed(amounts: list[str]) -> str:
        amounts = list(dict.fromkeys(amounts))[:4]
        return " and ".join([", ".join(amounts[:-1]), amounts[-1]]) if len(amounts) > 1 else amounts[0]

    line = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", sentence[:400]).split())[:160]
    return [f"{label} gives {listed(drafts)} in {line!r}, but your sources give {listed([amount.text for amount in facts])}: "
            f"{', '.join(map(repr, quotes))}. If the line is true, add it to your fact bank; if not, write it as your record does."
            for quotes, (drafts, facts) in told.items()]


_OF_THEM = re.compile(r"\s+of\s+(?:them|those|these|whom|which)\b", re.I)  # "Mentored engineers (11 of them)" counts them (#915).


# What a review or a test finds, by any of its names: "5 medium issues" are the "5 medium findings" of a fact. Only with the
# same word for how bad before it, since 6 issues of any other kind may not be.
_DEFECTS = frozenset({"issue", "finding", "problem", "defect", "bug", "fault"})


def _same_defects(after: str, noun: str, count: str, lines: Iterable[str]) -> bool:
    """Whether a draft's count of defects, `after` being its words, is a source's own under another of their names."""
    said = re.match(r"\s+([a-z]+)\s+", after, re.I)
    if not said or _stem(noun) not in _DEFECTS or not after[said.end():].startswith(noun):
        return False
    same = re.compile(rf"(?<![\w.,]){re.escape(count)}\s+{re.escape(said[1])}\s+([a-z]+)", re.I)
    return any(_stem(m[1]) in _DEFECTS for line in lines for m in same.finditer(line))


@functools.lru_cache(maxsize=16)
def _figures_given(sources: str) -> figures.Given:
    """The figures the sources give, with each small number they write in words read as digits too."""
    def digits(m: re.Match[str]) -> str:
        return next(iter(_worded(m[0])), m[0])
    return figures.given(f"{sources}\n{IN_WORDS.sub(digits, sources)}")


@functools.lru_cache(maxsize=16)
def _numbers_given(sources: str) -> NumberEvidence:
    """The numbers the sources give, as the assay holds a draft's to them."""
    return number_evidence(sources)


def figure_warnings(body: str, sources: str, label: str) -> tuple[list[str], str]:
    """A warning for each figure of a draft that the assay reads past, such as "three quarters" or "nine-tenths", and that no
    source gives in any form (#285), and the body with every such figure blanked, given or not, so count_warnings doesn't ask
    about its digits as counts. So is each multiple or share the assay reads by what it says, the 8 of "8 times over"; a number
    it reads so, the 60 of "6O", is asked about as any other is. Blocking one is the assay's, and what it reads or has blocked
    isn't found here."""
    warnings: list[str] = []
    rows = body.split("\n")
    for i, row in enumerate(rows):
        if row.lstrip().startswith(("#", "@ ")):
            continue
        found = figures.unread(row)
        blocked = [(told.start, told.end) for told in number_findings(row, _numbers_given(sources))] if found else []
        for figure in figures.apart(found, blocked):
            if not figures.holds(_figures_given(sources), figure):
                sentence = next((said for said in _sentences(row) if row[figure.start:figure.end] in said), row)
                quoted = " ".join(_BULLET.sub("", sentence, count=1).replace("\u2044", "/").split())[:160]
                warnings.append(f"{label} gives {figure.said}, {figure.read()}, in {quoted!r}, and no line of your sources gives that. "
                                "If it's true, add it to your fact bank; if not, change the line.")
        for q in figures.respelled(row):
            if q.kind == "number" and _gives(_numbers_given(sources), q):  # So "9.000" is asked about as 9,000, and not as 9.
                row = f"{row[:q.start]}{figures.plainly(q)}{row[q.end:]}"
        rows[i] = figures.blanked(row, [*((figure.start, figure.end) for figure in found),
                                        *((q.start, q.end) for q in figures.respelled(row) if q.kind == "multiple")])
    return list(dict.fromkeys(warnings)), "\n".join(rows)


# As the check read a figure before it read "4O", "x8" or "2/3" by what it says: by its digits alone.
_BY_DIGITS = NumberPolicy(forms=False)


@functools.lru_cache(maxsize=16)
def _digits_given(sources: str) -> NumberEvidence:
    return number_evidence(sources, False, _BY_DIGITS)


@functools.lru_cache(maxsize=16)
def _sentences_given(sources: str) -> tuple[tuple[str, NumberEvidence], ...]:
    """Each sentence of the sources, once, with the figures it gives."""
    said = dict.fromkeys(re.sub(r"^[\s>*+-]*|\*\*", "", sentence).strip() for row in sources.splitlines() for sentence in _sentences(row))
    return tuple((sentence, number_evidence(sentence, False)) for sentence in said if sentence)


class Elsewhere(NamedTuple):
    """A figure of a draft that its sources give only for something else: where it stands, what's said of it, and whether its
    digits, or a letter in it, blocked it before it was read by what it says."""
    row: int
    start: int
    end: int
    said: str
    blocks: bool


def _gives(evidence: NumberEvidence, q: Quantity) -> bool:
    """Whether evidence gives a figure, "9.000" only as 9,000."""
    return any(other in evidence.forms for other in q.also) if figures.two_ways(q) else number_held(evidence, q)


def figures_elsewhere(body: str, sources: str, label: str, terms: Callable[[str], list[str]] | None = None) -> list[Elsewhere]:
    """Each figure that's read by what it says and not by its digits, such as "6O", "$3.000.000", "x8" or "2/3", that the sources give
    in some form but not for what the draft says it of. Read by its digits it was blocked, most often, and the same figure for
    something else is no reason to let it by: "Hired 6O engineers" isn't in "60 logged runs" (#285). `terms` gives the terms a text
    would be blocked for, in a document that is. Where it can't be told what a figure is of, it's taken to be of something else."""
    found: list[Elsewhere] = []
    given = _numbers_given(sources)
    told: dict[tuple[str, tuple[str, ...]], tuple[str, ...]] = {}
    for i, row in enumerate(body.split("\n")):
        # "9.000" is 9,000 here only where they give that. Where they give a 9 alone, figure_warnings has it.
        written = [q for q in figures.respelled(row) if _gives(given, q)]
        if not written:
            continue
        digits = number_quantities(row, _BY_DIGITS)
        held = _digits_given(sources)
        unheld = [q for q in digits if not number_held(held, q, _BY_DIGITS)]
        for q in written:
            quotes = told.get((q.value, q.also))
            if quotes is None:
                quotes = told[q.value, q.also] = tuple(said for said, evidence in _sentences_given(sources) if _gives(evidence, q))
            start, end = max(0, q.start - MEASURE_REACH), q.end + MEASURE_REACH
            around, at = row[start:end], q.start - start
            for sentence in _sentences(around):
                begins = around.find(sentence)
                if begins <= at < begins + len(sentence):
                    around, at = sentence, at - begins
                    break
            to = at + len(q.text)
            if _of_the_same(around, at, to, "" if q.kind == "multiple" else figures.plainly(q), quotes, sources):
                continue
            # "Twentyfold" was never read by its digits, having none.
            blocks = any(other.start < q.end and q.start < other.end for other in unheld) and not q.text.lower().endswith("fold")
            if not blocks and terms:
                near = [(other.start - start, other.end - start) for other in digits if start <= other.start and other.end <= end]
                left = figures.blanked(row[start:end], near)
                blocks = bool(set(terms(_clean_markup(left))) - set(terms(_clean_markup(figures.blanked(left, [(q.start - start, q.end - start)])))))
            line = " ".join(_BULLET.sub("", around, count=1).replace("\u2044", "/").split())[:160]
            only = ", ".join(map(repr, _distinct_quotes([_quoted_at(said, q.value) for said in _nearest(around, quotes)])[:3]))
            as_read = q.text if q.kind == "multiple" else figures.plainly(q).strip()
            written_so = q.text.replace("\u2044", "/") + (f", or {as_read}," if as_read != q.text else "")
            told_as = f": {only}" if only else ""
            found.append(Elsewhere(i, q.start, q.end, f"{label} gives {written_so} in {line!r}, but your sources give that only for something "
                                   f"else{told_as}. If the line is true, add it to your fact bank; if not, change the line.", blocks))
    return found


def _of_the_same(sentence: str, start: int, end: int, read: str, quotes: tuple[str, ...], sources: str) -> bool:
    """Whether one of these source sentences, which all give the figure at sentence[start:end], gives it for what the sentence
    does. `read` is the figure as it's written most often, or "" for a multiple or a share. It's told by the noun it counts and
    the unit it's in, as count_warnings reads them, then by what it measures, or where neither is said, by any word of its own
    the two share."""
    alone = figures.blanked(sentence, [(q.start, q.end) for q in number_quantities(sentence) if q.end <= start or q.start >= end])
    if read:
        alone = f"{alone[:start]}{read}{alone[end:]}"
        if count_warnings(alone, sources, ""):
            return False
        noun = _count_noun(alone, end)
        if noun and not MEASURE_COMPARED.fullmatch(noun) and any(
                _same_noun(_stem(noun), _stem(word)) for said in quotes for word in _MEASURE_WORD.findall(said)):
            return True
    stems, _words, _before = _measured(alone, start, end)
    if stems:
        return _shares(stems, tuple((said, _measure_stems(_MEASURE_WORD.findall(said), source=True)) for said in quotes))
    own = _roots(figures.blanked(alone, [(start, end)]).replace("-", " "), 3)
    return any(own & _roots(said.replace("-", " "), 3) for said in quotes)


def _blanked_at(body: str, found: list[Elsewhere]) -> str:
    """A text without the figures at these places, each a space for each of its characters."""
    rows = body.split("\n")
    for one in found:
        rows[one.row] = figures.blanked(rows[one.row], [(one.start, one.end)])
    return "\n".join(rows)


def count_warnings(body: str, sources: str, label: str) -> list[str]:
    """A warning for each number a draft gives that its sources give only beside other words, or in another unit (#261),
    and for sole credit for an amount the sources say was shared, each quoting the source line, for the writer to judge
    (#568). None blocks: a number missing from the sources is number_errors' to report, and binding a number to the fact
    it counts, as a block, is the assay's (#261, #285)."""
    lines = _source_counts(sources)
    measures = _source_measures(sources)
    dated, lengths = _source_dates(sources)
    warnings: list[str] = []
    for row in body.splitlines():
        if row.lstrip().startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(row):
            quoted = " ".join(sentence.split())[:160]
            shared_here = SHARED.search(sentence)
            opening = re.match(r"\s*(?:(?:[-*+]|\d+\.)\s+)?", sentence).end()  # type: ignore[union-attr]
            # Each verb of sole credit, and where each clause breaks, read once, so each number finds its own by bisection.
            verbs = list(SOLE_CREDIT.finditer(sentence))
            verb_ends = [m.end() for m in verbs]
            breaks = [m.start() for m in re.finditer(r"[;:]", sentence)]
            measured = _Elsewhere(label, sentence, row)
            quantities = _undated(sentence)[0]  # A draft's own dates count nothing either.
            amounts = units.read(sentence, quantities)
            wrong_units: list[tuple[str, str, list[tuple[units.Amount, str]]]] = []
            for q in quantities:
                if q.kind == "percent":
                    held = measures.get(("percent", q.value))
                    # One the sources don't give is number_errors' to block.
                    if held and (found := measured.warning(q.kind, q.value, q.text, q.start, q.end, held)):
                        warnings.append(found)
                    continue
                amount = amounts.get(q.start)
                others = _other_units(amount, q.value, sources) if amount else []
                if amount and others:
                    wrong_units.append((amount.text, q.value, others))
                    continue
                # A year counts nothing here, and a comma after a number ends the clause, not the number.
                if q.kind != "number" or re.fullmatch(r"(?:19|20)\d\d", q.value):
                    continue
                written = q.text.rstrip(",")
                end = q.start + len(written)
                if _labelled(sentence, q.start, opening):
                    continue  # "ISO 26262 audits" and "the Model 3 robots" name a thing; they count nothing.
                holding = [(line, stems, shared) for line, values, stems, shared, _worded in lines if q.value in values]
                if not holding and q.value not in dated:
                    continue  # Not in the sources: number_errors blocks it.
                # What they give in words is theirs too, "seven months" for "7 months".
                in_words = [(line, stems) for line, _values, stems, _shared, worded in lines if q.value in worded]
                noun = _count_noun(sentence, end)
                # "42 seconds" is the sources' 42 s, not another thing they'd count. An amount they give only in another
                # unit, 0.5 s for 500 ms, is no more the 0.5 they give for something else.
                same_amount = amount is not None and others is None
                given = _given_as(amount, q.value, sources) if amount and same_amount else []
                if not holding and not same_amount and not in_words:
                    # Only a date's day or month backs it (#905). The years a timeline gives back a claim of that long.
                    length = re.match(r"\+?[\s-]+(year|month)s?\b", sentence[end:end + 12], re.I)
                    if (length and (length[1].lower(), int(q.amount or 0)) in lengths or q.start < opening
                            or re.search(r"[\w/:#]$", sentence[max(0, q.start - 1):q.start])
                            or not noun and (sentence[end:end + 1] in tuple(")]/:-–x×") or not re.search(r"[A-Za-z]", sentence)
                                             or re.search(r"[+–(\[-]$", sentence[max(0, q.start - 1):q.start]) and not _OF_THEM.match(sentence, end)
                                             or NUMBER_LABEL.search(sentence, max(0, q.start - 16), q.start))):
                        continue
                    counted = f"{written} {noun}" if noun else written
                    warnings.append(
                        f"{label} gives {counted!r} in {quoted!r}, but your sources give {written} only in a date. If "
                        f"{counted if noun else 'the line'} is true, add it to your fact bank; if not, change the line.")
                    continue
                if amount and same_amount and not given:
                    # It's held to what they give that amount for, as one in their own unit is (#718).
                    if found := measured.warning("amount", amount.text, amount.text, q.start, amount.end, _amount_told(amount, sources)):
                        warnings.append(found)
                    continue
                # Nor is a rate its sources give by name, the 60 fps of "60 frames per second".
                its_unit = same_amount and (amount and amount.named and not noun or noun in units.SYMBOLS or noun.lower() in units.WORDS
                                            or bool(amount and not amount.named and any(other.named for other in given)))
                often = re.match(r"\s+([a-z]+)", sentence[end:end + 12], re.I) if amount and others == [] and not noun else None
                if often and often.group(1).lower() in units.OFTEN:
                    noun = often.group(1)  # "Hired 4 daily" counts the days, where they never say how often (#718).
                counted_by = [*(stems for _line, stems, _shared in holding), *(stems for _line, stems in in_words)]
                if (noun and not its_unit and not any(_same_noun(_stem(noun), stem) for stems in counted_by for stem in stems)
                        and not _same_defects(sentence[end:], noun, written, (line for line, _stems, _shared in holding))):
                    said = ", ".join(repr(quote) for quote in _distinct_quotes(
                        [_quoted_at(line, q.value) for line in _nearest(
                            sentence, [*(line for line, _stems, _shared in holding), *(line for line, _stems in in_words)])])[:3])
                    warnings.append(
                        f"{label} counts {f'{written} {noun}'!r} in {quoted!r}, but your sources give {written} only for "
                        f"something else: {said}. If {written} {noun} is true, add it to your fact bank; if not, change "
                        "the line.")
                    continue
                # The last such verb before the number, in its clause.
                k = bisect.bisect_right(verb_ends, q.start) - 1
                split = bisect.bisect_left(breaks, q.start) - 1
                credit = verbs[k] if k >= 0 and (split < 0 or breaks[split] < verbs[k].end()) else None
                if credit and not shared_here and holding and all(q.value in shared for _line, _stems, shared in holding):
                    verb = credit.group(0)
                    warnings.append(
                        f"{label} gives you the credit for {written} in {quoted!r} ({verb!r}), but your sources say it "
                        f"was shared: {_quoted_at(holding[0][0], q.value)!r}. Say what your part was, as they do.")
                elif amount and its_unit:
                    # "42 seconds" is held to what it measures as "42 s" is, and so is "a 42-second wait" (#718).
                    held = _amount_told(amount, sources)
                    if (CHANGED_BY.search(sentence, max(0, q.start - 24), q.start)
                            and any(MEASURE_CHANGED.fullmatch(m.group(0)) for m in _MEASURE_WORD.finditer(sentence, max(0, q.start - MEASURE_REACH), q.start))
                            and _never_the_change(amount._replace(text="", end=0), tuple(said for said, _stems in held))):
                        quotes = ", ".join(repr(quote) for quote in _distinct_quotes([_quoted_at(said, q.value) for said, _stems in held])[:3])
                        warnings.append(
                            f"{label} gives {amount.text} as how much something changed in {re.sub(r'^(?:[-*+]|[0-9]+[.]) +', '', quoted)!r}, "
                            f"but your sources give it only as what it was before or after: {quotes}. If the line is true, add it to "
                            "your fact bank; if not, change the line.")
                    # "I've spent 12 years building controllers" says what the years were in in other words than the facts do.
                    elif (not re.match(r"\s+years?\b", sentence[end:end + 12], re.I) or _measured(sentence, q.start, amount.end)[0]) and (
                            found := measured.warning("amount", q.value, amount.text, q.start, amount.end, held)):
                        warnings.append(found)
                elif not noun and not (sentence[end:end + 1] in tuple(")]/:-–x×") or q.start < opening
                                       or re.search(r"[\w/:#+–-]$|[(\[]$", sentence[max(0, q.start - 1):q.start])
                                       or NUMBER_LABEL.search(sentence, max(0, q.start - 16), q.start)):
                    held = measures.get((q.kind, q.value), ()) + tuple(
                        (line, _measure_stems(_MEASURE_WORD.findall(line), source=True)) for line, _stems in in_words)
                    if held and (found := measured.warning(q.kind, q.value, written, q.start, end, held)):
                        warnings.append(found)
            warnings += _unit_warnings(wrong_units, sentence, label)
    return list(dict.fromkeys(warnings))


# #583: a win claimed over an event the sources give as less than a win, "Won the ICRA 2024 Best Paper Award" where the
# fact bank says "Best Paper finalist, ICRA 2024", blocks a draft with the source line quoted (#736). The record may hold
# the win in other words, so the line can be confirmed as honest, as one blocked for a title can.
# What a draft says that claims the win, and what a source says that is less than one.
WIN = re.compile(r"\b(?:won|wins?|winning|winners?|awarded|awards?|prizes?|recipient|first[ -]place|1st[ -]place|champions?|"
                 r"victor(?:y|ious)|(?:placed|came|finished|took|ranked)\s+(?:in\s+)?(?:first|1st|(?:the\s+)?top\s+(?:spot|place|honou?rs)))\b", re.I)
# "Nominated" and "shortlisted" only as said of you, "nominated for" or "was shortlisted", never as what you did to
# others, "nominated 3 engineers" or "shortlisted 40 candidates".
LESSER = re.compile(r"\b(?:semi-?finalists?|finalists?|nominees?|nominations?|runners?-up|honou?rable mentions?|"
                    r"highly commended|(?:nominated|short-?listed|long-?listed)(?=\s+(?:for|as|to|in|at|by|among|twice)\b|"
                    r"\s*(?:[,.;:()]|$)))", re.I)
# A negative just before a win word, as in "didn't win" or "never won", read in the few characters before it.
WIN_DENIED = re.compile(r"(?:\bnot|\bnever|\bno|n't|n’t)\W+(?:\w+\W+)?$", re.I)
# The words an event is named by are a line's own: not those that join it to its sentence, nor what says how it went.
AWARD_STOP = COUNT_STOP | {"work", "team", "received", "receive", "receiving", "got", "earned", "named", "honoured",
                           "honored", "place", "nomination", "award", "awards", "won", "win", "wins", "winning",
                           "winner", "winners", "awarded", "prize", "prizes", "recipient", "first", "1st", "not",
                           "never", "didn't", "didn’t", "was", "part", "champion", "champions", "victory", "took", "came",
                           "placed", "finished"}
# #603: an honour is claimed by naming it, whatever the verb: "Took Best Paper at ICRA", "Best Paper, ICRA 2024". What
# names one: "Best Student Paper", "Engineer of the Year", "the Osprey Fellowship", "Lakeshore Excellence Award".
HONOUR = re.compile(r"\b(?P<best>best)(?:[ -][a-z][\w'’]*){1,3}|\b[a-z][\w'’-]*\s+of\s+the\s+(?:year|month|quarter|decade)\b|"
                    r"(?-i:\b(?:[A-Z][\w'’-]*\s+){1,5}(?:Fellowship|Scholarship|Medal|Trophy|(?P<award>Awards?|Prize))\b)", re.I)
# What an honour's name goes on to that leaves it an honour; any other word in lowercase makes it another thing, as
# "Best Paper session" or "the best paper towels", and so do these in capitals.
HONOUR_GOES_ON = COUNT_STOP | {"honor", "honors", "honour", "honours", "recognition", "title", "distinction", "home", "twice"}
HONOUR_ASIDE = re.compile(r"(?:sessions?|tracks?|shortlists?|lists?|candidates?|committees?|jury|juries|panels?|categor(?:y|ies)|"
                          r"contests?|competitions?|nominat\w+|chairs?|judges?|judging|review\w*|ceremon(?:y|ies))", re.I)
# How many an honour was won over, which doesn't say it was missed: "Among 400 submissions, ..." (#619).
_FIELD_SIZE = (r"(?:(?:the|over|about|nearly|some|more\s+than)\s+)*(?:\d[\d,]*\+?|\w+teen|\w+ty|hundreds\s+of|thousands\s+of|dozens\s+of)\s+"
               r"(?:\w+\s+)?(?:submissions|papers|entries|entrants|teams|applicants|competitors|contestants|posters|demos|projects|engineers|students)\b"
               r"(?!\s+(?:up|considered|short-?listed|nominated|in\s+(?:contention|the\s+running))\b)")
# What says it was won after all, in a clause of its own after one of those: "competed for and took Best Paper" (#619).
WON_THEN = re.compile(
    r"(?:[,;:—–]|\b(?:and|but|then|before|after)\b)\s*(?:(?:and|but|also|then|later|eventually|finally|I|we|mine|ours|(?:my|our)(?:\s+[\w-]+){1,3}?)\s+)*"
    r"(?:took|taking|received|receiving|won|winning|earned|earning|landed|secured|claimed|got|captured|clinched|collected|"
    r"(?:picked\s+up|walked\s+away\s+with|came\s+away\s+with)|(?:was|were)\s+(?:awarded|given|named|selected|chosen|voted))\b|\bbehind\b", re.I)
# What says, before an honour, that it was only sought, was someone else's to win, or was missed.
NOT_WON = re.compile(
    r"\b(?:up|considered|eligible|appl(?:y|ied|ying)|entered|submitted|compet(?:e|ed|ing)|contend(?:er|ers|ed|ing)?|vied|vying|"
    r"ran|running|candidates?|recommended|put\s+forward|nominat\w+|short-?list\w*|long-?list\w*)\b[^.;]{0,40}\bfor\b[^.;]{0,30}$|"
    r"\b(?:judg(?:ed|ing)|chair(?:ed|ing)?|on\s+the\s+(?:jury|panel|committee)|sponsor(?:ed|ing)?|reproduc(?:ed|ing)|extend(?:ed|ing)|"
    r"cit(?:ed|ing)(?![^.;]{0,60}\bfor\s+(?:[\w'’-]+\s+){0,6}$)|"
    r"announc(?:ed|ing)|organi[sz](?:ed|ing)|present(?:ed|ing)\s+the|nearly|almost|narrowly|miss(?:ed|ing)?|lost|"
    # "Recognised among peers with the ... Award" and "among my awards: ..." say it was given.
    rf"(?:(?<!from\s)among|one\s+of)(?!\s+(?:my|our)\b)(?!\s+{_FIELD_SIZE})(?![^.;]{{0,60}}\bwith\s+(?:[\w'’-]+\s+){{0,6}}$)|"
    r"(?:close|short|shy)\s+(?:to|of)|built\s+on|based\s+on)\b[^.;]{0,60}$|"
    r"(?:\bnot|\bnever|\bno|\bwithout|n't|n’t)\W+(?:[\w'’-]+\W+){0,3}$", re.I)
NOT_WON_REACH = 120
# A contest taken is a contest won, as in "took the 2022 Madison robotics hackathon".
_CONTEST = (r"(?:(?!(?:to|in|at|for|from|on|part|place|with|over)\b)[\w'’-]+\s+){0,7}?"
            r"(?:hackathon|competition|contest|challenge|tournament|championship|olympiad|cup|league|title|trophy)\b"
            r"(?!\s+(?!(?:in|at|for|with|and|by|twice|outright)\b)[a-z])")
TOOK_CONTEST = re.compile(rf"\b(?:took|taken|taking|claimed|captured|clinched|swept)\s+{_CONTEST}", re.I)
# A placing below first, with the verb it's the object of: "took second place", "won the 2022 hackathon's 3rd prize". It
# claims no win, so it's set aside, and what's said beside it is still read (#719): "took second place in 2021 and won the
# 2022 hackathon". One verb can have both: "won second place in 2021 and the 2022 hackathon" (`both`).
_LOWER_PRIZE = (r"\b(?:(?:second|third|fourth|2nd|3rd|4th)[ -](?:place|prize)(?:[ -](?:awards?|prizes?|medals?|trophy|finish|winners?))?\b|"
                r"(?:silver|bronze)\s+medal\w*)")
LOWER_PLACE = re.compile(
    rf"\b(?:won|wins?|winning|awarded|took|taken|taking|claimed|received|earned|captured|secured|landed|got|given)\s+"
    rf"(?:(?!(?:{'|'.join(sorted(COUNT_STOP - {'a', 'an', 'the', 'my', 'our', 'his', 'her', 'their'}))}|\w+ing)\b)[\w'’-]+\s+){{0,7}}?{_LOWER_PRIZE}"
    rf"(?:[^.;]{{0,80}}?\s(?:and|plus|&|as\s+well\s+as)\s+(?:(?:the\s+)?(?:first|1st|gold|top\s+(?:spot|honou?rs))\s+(?:at|in)\s+)?(?P<both>(?=(?:the|an?|our)\s|\d|(?-i:[A-Z])){_CONTEST}))?|"
    rf"{_LOWER_PRIZE}|\b(?:placed|came|finished|ranked)\s+(?:in\s+)?(?:second|third|fourth|2nd|3rd|4th)\b", re.I)
_CAME_LOWER = re.compile(r"placed|came|finished|ranked", re.I)
# "First at the 2022 hackathon", with no verb of its own, is a win where a placing or a win stands before it: "a silver
# medal in 2021, first at the 2022 hackathon". "First at Automate and then at ICRA" is an order (#734).
FIRST_AT = re.compile(rf"(?<=[,;])(\s+(?:and\s+|then\s+)?(?:first|1st))(?=\s+(?:at|in)\s+(?=(?:the|an?|our)\s|\d|(?-i:[A-Z])){_CONTEST}"
                      r"(?![^.;]{0,80}\b(?:then|later|again|next)\b))", re.I)
_PLACED = re.compile(rf"{WIN.pattern}|{LOWER_PLACE.pattern}|\b(?:gold|silver|bronze)\b", re.I)
# A win by people you taught, which isn't said to be yours (#734). Only people, never a thing you made, "trained the robot that
# won", nor a team you ran, "supervised the team"; and only where teaching them is all the clause says, not "led and mentored",
# and the event, with its place or year, ends the sentence, since what goes on may be yours: ", writing its firmware".
_EVENT_KIND = r"(?:hackathon|competition|contest|challenge|tournament|championship|olympiad|cup|league|title|trophy|awards?|prize)\b"
_EVENT_ENDS = (r"(?:\s+(?:in|at|on)\s+(?:the\s+)?(?:(?!(?:First|Won|Winning|Winner)\b)(?-i:[A-Z])[\w'’-]*|\d{4})"
               r"(?:,?\s+(?:(?!(?:First|Won|Winning|Winner)\b)(?-i:[A-Z])[\w'’-]*|\d{4})){0,4})?(?:\s+was\s+an?\s+\w+|\s+for\s+\d+\s+\w+)?\s*[.!)]*\s*$")
_CLAUSE_IS = r"(^\W*(?:Also\s+)?|[;:]\s+|\bI(?:['’]ve|\s+have)?\s+(?:(?:also|later|then)\s+)?)"
THEIR_WIN = re.compile(rf"{_CLAUSE_IS}((?:mentor|coach|advis|tutor|teach)(?:ed|ing)|taught)(\s+(?:(?!(?:and|or|as|I|we|me|my|our|us|on|with|by|for|at|in|"
                       r"from|to|into|against|alongside|beside|behind|that|who|which)\b)[\w'’-]+\s+){0,5}?(?:teams?|students?|groups?|interns?)\s+"
                       r"(?:that|who|which)\s+(?:(?:later|then|went\s+on\s+to)\s+)?)(?:won|win|took|take)\b"
                       rf"(?=\s+(?:(?!(?:and|or|as|by|with|while|when|after|using|that|which)\b)[\w'’-]+\s+){{0,8}}?{_EVENT_KIND}{_EVENT_ENDS})", re.I)
# Nor are the awards at an evening you hosted: straight after the event's own name, which has no verb in it, "a demo earning
# 2022 hackathon awards".
HOSTED_AWARDS = re.compile(rf"{_CLAUSE_IS}(host(?:ed|ing)\s+the\s+)((?:(?!(?:Win|Won|Earn)\w*\s)(?:\d[\w'’-]*|(?-i:[A-Z])[\w'’-]*|annual|hackathon|"
                           r"competition|contest|challenge|tournament|championship|olympiad|cup|league)\s+){1,8})awards\b"
                           rf"(?=(?:\s+(?:evening|night|ceremony|dinner|show|gala))?{_EVENT_ENDS})", re.I)
# What, anywhere else in the sentence, may say you were in it yourself. In doubt, the win is read as claimed.
_TOOK_PART = re.compile(r"\b(?:I|me|my|mine|myself|we|us|our|ours|ourselves|led|lead(?:er|ing)?|headed|ran|captain\w*|co-?captain\w*|built|building|designed|"
                        r"wrote|programmed|drove|flew|piloted|operated|member|joined|played|competed|entered|earned|received|got|took|"
                        r"and\s+(?:\w+\s+){1,2}(?:its|their))\b", re.I)


def _wins_of_others_aside(sentence: str) -> str:
    """The sentence with a win that isn't said to be yours set aside, unless the rest of it may say you were in it."""
    for pattern, instead in ((THEIR_WIN, r"\1\2\3competed for"), (HOSTED_AWARDS, r"\1\2\3evening")):
        if pattern.search(sentence) and not _TOOK_PART.search(pattern.sub(" ", sentence)):
            sentence = pattern.sub(instead, sentence)
    return sentence


# How many of an event's words on each side of what the source calls it are read as its name.
EVENT_WORDS = 4
_EVENT_WORD = re.compile(r"[A-Za-z][\w'’-]*")


def _event_words(text: str) -> list[str]:
    """The words of a piece of text that could name an event, as stems: no number, and none of AWARD_STOP."""
    return [_stem(word) for word in _EVENT_WORD.findall(text) if word.lower() not in AWARD_STOP
            and not LESSER.fullmatch(word)]


# A year, which says which of a series of events a line is about: neither honour nor name, so no event word.
EVENT_YEAR = re.compile(r"\b(?:19|20)\d\d\b")


def _event_years(text: str) -> frozenset[str]:
    return frozenset(EVENT_YEAR.findall(text))


def _other_year(one: frozenset[str], other: frozenset[str]) -> bool:
    """Whether two lines that both name years name none in common, so they're about different events of a series."""
    return bool(one and other and not one & other)


def _marked_years(found: frozenset[str]) -> frozenset[str]:
    """The years an honour's words carry, each marked with "#" so no word can be one."""
    return frozenset(word[1:] for word in found if word.startswith("#"))


def _named_by(found: frozenset[str]) -> frozenset[str]:
    """An honour's words without its years."""
    return frozenset(word for word in found if not word.startswith("#"))


def _honour_sought(sentence: str, start: int, end: int) -> bool:
    """Whether an honour named at sentence[start:end] was only sought, judged or missed there, or is part of the name of
    something else, as in "the Best Paper session"."""
    before = sentence[max(0, start - NOT_WON_REACH):start]
    won = max((m.end() for m in WON_THEN.finditer(before)), default=0)
    if NOT_WON.search(before, won):
        return True
    if sentence.startswith("best", start) and re.search(r"\b(?:my|our|his|her|their)\s+$", before, re.I):
        return True  # "My best paper on odometry" names no honour, as "Best Paper" does.
    after = re.match(r"[\s-]+([A-Za-z][\w'’]*)", sentence[end:end + 40])
    word = after.group(1) if after else ""
    return bool(word) and (bool(HONOUR_ASIDE.fullmatch(word)) or word.islower() and word not in HONOUR_GOES_ON
                           and not WIN.fullmatch(word))


def _honour_name(clause: str) -> str:
    """A pattern for the honour a clause of the sources names, as a draft may write it with or without "Award", or ""."""
    for found in HONOUR.finditer(clause):
        words = re.split(r"[\s-]+", found.group(0))
        if found.group("best"):
            words = list(itertools.takewhile(lambda word: word.lower() not in COUNT_STOP and not LESSER.fullmatch(word)
                                             and not WIN.fullmatch(word), words))
        elif found.group("award"):
            words = words[:-1]
            if len(words) < 3:
                continue  # "Kestrel Innovation" without its "Prize" may name anything of Kestrel's.
        if len(words) > 1:
            award = r"(?:[\s-]+(?:awards?|prize))?" if found.group("award") else ""
            return r"\b" + r"[\s-]+".join(re.escape(word) for word in words) + award + r"\b"
    return ""


def _without_terms(sources: str, cfg: dict[str, Any]) -> str:
    """The sources without the rows of approved-terms.txt, or any other .txt source: a term there says a word may be used,
    not that what it names was won (#626)."""
    terms = {row.strip() for rel in cfg["guard"]["approved_sources"] if rel.lower().endswith(".txt")
             for row in _source_text(rel).splitlines()} - {""}
    return "\n".join(row for row in sources.splitlines() if row.strip() not in terms) if terms else sources


def _claims_a_win(clause: str) -> bool:
    """Whether a clause of the sources claims a win: in so many words, or by naming an honour."""
    return bool(WIN.search(clause)) or any(not _honour_sought(clause, m.start(), m.end()) for m in HONOUR.finditer(clause))


@functools.lru_cache(maxsize=16)
def _honours(sources: str) -> tuple[tuple[tuple[str, str, frozenset[str], str], ...], tuple[frozenset[str], ...]]:
    """What the sources say of honours: each clause that gives one as less than a win, as (the clause as quoted, what
    it calls it, the words that name the event, up to EVENT_WORDS on each side, stopping at a win word or the clause's
    end, and a pattern for the honour it names), and the words of each clause that claims a win and says nothing less. A clause is a sentence's part between
    semicolons, so "finalist in 2023; won in 2024" is one of each."""
    lesser: dict[str, tuple[str, str, frozenset[str], str]] = {}
    wins: list[frozenset[str]] = []
    for row in sources.splitlines():
        for sentence in _sentences(row):
            for clause in sentence.split(";"):
                said = LESSER.search(clause)
                if said is None:
                    if _claims_a_win(clause):
                        # Its years ride along, marked so no word can be one (round 4's QA, bug 5).
                        wins.append(frozenset(_event_words(clause)) | {f"#{year}" for year in _event_years(clause)})
                    continue
                before, after = clause[:said.start()], clause[said.end():]
                # Read outward from what it's called, as far as a win word, which starts another event: "nominated for
                # Engineer of the Year after winning 3 accounts".
                stop = WIN.search(after)
                after = after[:stop.start()] if stop else after
                stops = list(WIN.finditer(before))
                before = before[stops[-1].end():] if stops else before
                words = frozenset(_event_words(before)[-EVENT_WORDS:] + _event_words(after)[:EVENT_WORDS])
                quoted = re.sub(r"^[\s>*+-]*|\*\*", "", clause).strip().rstrip(" .")
                key = " ".join(quoted.split()).casefold()
                if words and key not in lesser:
                    lesser[key] = (quoted, said.group(0).lower(), words | {f"#{year}" for year in _event_years(clause)},
                                   _honour_name(clause))
    return tuple(lesser.values()), tuple(wins)


# Where a sentence goes from one thing won to the next: "Best Paper at IROS 2022 and the 2022 Robotics Hackathon" (#840).
WON_NEXT = re.compile(r"\s*[,;]\s+(?:(?:and|but|then|also)\s+)?|\s+(?:and|but|then|plus|&|as\s+well\s+as)\s+", re.I)
# What the next thing opens with when it's won too: a win of its own, or a contest that the verb before it still governs.
WON_ITEM = re.compile(rf"(?:(?:I|we|also|then|later|of|the|a)\s+){{0,3}}(?:{WIN.pattern})", re.I)
CONTEST_ITEM = re.compile(rf"(?:of\s+)?(?=(?:the|an?|our)\s|\d|(?-i:[A-Z])){_CONTEST}", re.I)
# A verb after the win that governs what follows instead: "for work shown at Automate and the 2022 Robotics Hackathon".
OTHER_VERB = re.compile(r"\b\w+(?:ed|wn|ing|ilt)\s+(?:at|in|during|for|to|by)\b", re.I)


def _things_won(sentence: str) -> list[str]:
    """Each thing a sentence says was won, as its own words, when it says more than one (#840)."""
    pieces = WON_NEXT.split(sentence)
    things: list[str] = []
    governed = False
    for i, piece in enumerate(pieces):
        said = WON_ITEM.match(piece) if i else next(
            (m for m in WIN.finditer(piece) if not WIN_DENIED.search(piece, max(0, m.start() - 24), m.start())), None)
        if said or governed and CONTEST_ITEM.match(piece):
            things.append(piece)
            governed = not OTHER_VERB.search(piece, said.end() if said else 0)
        else:
            governed = False
    return things if len(pieces) > 1 else []


def award_errors(body: str, sources: str, label: str, rows_out: dict[str, set[int]] | None = None) -> list[str]:
    """A finding for each win a sentence claims (won, winner, award, prize, first place), or names the honour with
    any verb or none ("Took Best Paper at ICRA", #603), over an event the sources give only as a finalist, a nomination,
    a shortlisting, a runner-up or an honorable mention, quoting the source line (#583). The event is the same where the
    sentence, or one of the things it says was won, shares at least two of the words that name it in the source, or its one
    word, and no source clause that claims a win shares as many. A sentence that says the lesser honour itself or denies the win has none, and a
    placing below first claims none. rows_out is as in title_errors."""
    lesser, wins = _honours(sources)
    if not lesser:
        return []
    errors: list[str] = []
    for at, row in enumerate(body.splitlines()):
        if row.lstrip().startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(row):
            if LESSER.search(sentence):
                continue  # It says the lesser honour, as the record does, or names both.
            # A contest that "came second" keeps a verb of its own, so no "won" before it is said of it: "Won Best Paper; the
            # hackathon came second".
            whole, sentence = sentence, _wins_of_others_aside(sentence)
            placed = _PLACED.search(sentence)
            if placed:
                sentence = sentence[:placed.end()] + FIRST_AT.sub(r"\1 place", sentence[placed.end():])
            sentence = LOWER_PLACE.sub(
                lambda m: f" took {m['both']} " if m["both"] else " placed " if _CAME_LOWER.match(m[0]) else " ", sentence)
            wins_said = list(WIN.finditer(sentence))
            undenied = [m for m in wins_said if not WIN_DENIED.search(sentence, max(0, m.start() - 24), m.start())]
            if wins_said and not undenied:
                continue
            claimed = (any(not (re.match(r"award|prize", m.group(0), re.I) and m.group(0).lower() != "awarded"
                                and _honour_sought(sentence, m.start(), m.end())) for m in undenied)
                       or bool(TOOK_CONTEST.search(sentence)))
            whole_years = _event_years(sentence)
            quoted = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", whole).split())[:160]
            # The sentence, then each thing it says was won, so a win on record covers only its own (#840).
            for said in (sentence, *(_things_won(sentence) if claimed else ())):
                words = set(_event_words(said))
                # The year a line names says which of a series of events it is, as "runner-up in 2018" beside "won in
                # 2017": an honour or a win of another year isn't this one (round 4's QA, bug 5).
                years = _event_years(said) or whole_years
                named = [honour for honour in lesser if not _other_year(years, _marked_years(honour[2]))
                         and (claimed or honour[3] and any(not _honour_sought(said, m.start(), m.end())
                                                           for m in re.finditer(honour[3], said, re.I)))]
                # Each event in turn, nearest first, by the words no event before it has taken, so a line that claims two
                # wins has a finding for each: confirming it lets both by (#736).
                while True:
                    shared, best = 0, None
                    for honour in named:
                        count = len(words & _named_by(honour[2]))
                        if count >= min(2, len(_named_by(honour[2]))) and count > shared:
                            shared, best = count, honour
                    if best is None or any(len(words & _named_by(won)) >= shared and not _other_year(years, _marked_years(won))
                                           for won in wins):
                        break
                    words -= _named_by(best[2])
                    message = f"{label} claims a win in {quoted!r}, but your sources say {best[1]}: {best[0]!r}. {_RECORD_CALLS_IT}"
                    errors.append(message)
                    if rows_out is not None:
                        rows_out.setdefault(message, set()).add(at)
    return list(dict.fromkeys(errors))


_RECORD_CALLS_IT = "Say what the record says."


def _confirmed_wins(rows: list[str], set_aside_text: Callable[[str], str], titles: Callable[[str], list[str]], sources: str, label: str) -> list[str]:
    """A warning for each win that a line you confirmed claims and your sources call less, where it's a line blocked for a title as
    well (#734): one confirmed before a win blocked was only asked about its title. One that claims only the win was confirmed for it."""
    found: list[str] = []
    for row in rows:
        if row != UNCONFIRMED and (wins := award_errors(set_aside_text(row), sources, label)) and titles(row):
            found += [win.replace(_RECORD_CALLS_IT, "You confirmed this line for its title, so make sure the win is true too.") for win in wins]
    return list(dict.fromkeys(found))


# #870: a fact that says what you didn't do, as "Studied for the PMP, but has not sat the exam" does, approves its words,
# and nothing read its limit. A draft that says more of what it names than its other words do is worth a look. These few
# words are the limits read: "the only engineer" and "not only" limit nothing, and what
# "isn't on record" is the record's own gap.
_DENIES = re.compile(r"\b(?:not|never|cannot|someone\s+else)\b|n['’]t\b", re.I)
_LIMIT = re.compile(rf"{_DENIES.pattern}|(?<!\bthe )(?<!\bmy )(?<!\bour )(?<!-)\bonly\b(?!-|\s+other\b)", re.I)
_ON_RECORD = re.compile(r"\bon\s+record\b", re.I)
# Where what a limit is about stops: it reaches over a comma or a "but", not to another thing said in the same line.
_LIMIT_PART = re.compile(r"[;()]|—|\s[-–]\s|\b(?:while|whereas)\b|(?<=[.!?])\s+", re.I)
_LIMIT_CLAUSE = re.compile(r"[,:]|\b(?:but|though|although|however|so)\b", re.I)
# A limit that points back at the part before it: "someone else administered it".
_POINTS_BACK = re.compile(r"\b(?:it|them|that|this|one|either|those)\W*$", re.I)
_LIMIT_WORD = re.compile(r"[A-Za-z][\w+#'’-]*")
LIMIT_QUOTE = 200


# "Staff Engineer, not Principal Engineer": the name after "not" is all it denies, and what's before it is said plainly.
_NOT_THAT_NAME = re.compile(r",\s+not\s+(?:an?\s+|the\s+)?[A-Z][\w+#-]*(?:\s+(?:of\s+)?[A-Z][\w+#-]*)*\s*$")


class _Limited(NamedTuple):
    """What one fact limits: the fact as quoted, the roots of its words, of those outside the limit itself, and of what
    each limit denies, as "owned the budget" is in "someone else owned the budget"."""
    said: str
    roots: frozenset[str]
    done: frozenset[str]
    denied: tuple[frozenset[str], ...]


def _roots(text: str, least: int = 1) -> set[str]:
    """The roots of a text's words, or of those of `least` letters or more that say something of their own."""
    return {_root(_stem(word)) for word in _LIMIT_WORD.findall(text) if len(word) >= least and (least == 1 or word.lower() not in COUNT_STOP)}


@functools.lru_cache(maxsize=16)
def _limits(sources: str) -> tuple[tuple[_Limited, ...], frozenset[str], frozenset[str]]:
    """Each thing the sources limit, and the vocabulary() and the roots of all they say with no limit, which is enough to
    say a thing plainly whatever another fact limits."""
    limited: list[_Limited] = []
    plain: list[str] = []
    for row in sources.splitlines():
        read = re.sub(r"[^;.()]+", lambda m: " " * len(m[0]) if _ON_RECORD.search(m[0]) else m[0], row)
        read = claims.NOT_A_NEGATIVE.sub(lambda m: " " * len(m[0]), read)
        if row.startswith("#") or not _LIMIT.search(read):
            plain.append(row)
            continue
        parts, at = [], 0
        for cut in _LIMIT_PART.finditer(read):
            parts.append((at, cut.start(), read[max(0, at - 1):at] == "("))
            at = cut.end()
        parts.append((at, len(row), read[max(0, at - 1):at] == "("))
        kept = 0  # Where what's still to be called plain begins.
        for i, (start, end, aside) in enumerate(parts):
            ends = [cut.start() + start for cut in _LIMIT_CLAUSE.finditer(read[start:end])] + [end]
            clauses = list(itertools.pairwise([start, *ends]))
            held = [clause for clause in clauses if _LIMIT.search(read, *clause)]
            if not held:
                continue
            reach = held[-1][1]
            back = i and (aside or _POINTS_BACK.search(read, max(start, reach - 24), reach))
            begins = parts[i - 1][0] if back else start
            shown = begins
            if len(held) == 1 and (other := _NOT_THAT_NAME.search(row[start:end])):
                begins = start + other.start()
            # What was done all the same: the words before a "not", and all of a clause that only says "only".
            done = " ".join([row[begins:start], *(row[a:b] if (stop := _DENIES.search(read, a, b)) is None else row[a:stop.start()]
                                                  for a, b in clauses if a < reach)])
            said = re.sub(r"^[\s>*+.,-]*", "", row[shown:reach + (row[reach:reach + 1] == ")")]).strip().rstrip(" .")
            limited.append(_Limited(said if len(said) <= LIMIT_QUOTE else f"…{said[-LIMIT_QUOTE:]}",
                                    frozenset(_roots(row[begins:reach])), frozenset(_roots(done)),
                                    tuple(frozenset(_roots(row[stop.end():b], 4)) for a, b in held if (stop := _DENIES.search(read, a, b)))))
            plain.append(row[kept:max(kept, begins)])
            kept = reach
        plain.append(row[kept:])
    said_plainly = "\n".join(plain)
    return tuple(limited), frozenset(vocabulary(said_plainly)), frozenset(_roots(said_plainly))


def _doings(clause: str, opens: bool) -> list[str]:
    """The words of a clause that say what was done, "Holds" or "shipped", or "running" where there's no other. `opens`
    says it opens its sentence, where a capital is no name's. The "have" of "have used" says nothing of its own."""
    words = _LIMIT_WORD.findall(clause)
    done = [word for i, word in enumerate(words) if _verb_like(word.lower()) or word.lower() in IRREGULAR_VERBS or word.lower() == "used"
            or opens and i == 0 and re.fullmatch(r"[A-Z][a-z]+(?:s|ed)", word)]
    return ([word for i, word in enumerate(done) if word.lower() not in ("have", "has", "had") or i == len(done) - 1]
            or [word for word in words if word.endswith("ing")])


def limit_warnings(rows: Iterable[str], sources: str, label: str, set_aside_text: Callable[[str], str],
                   disclaimers: list[str]) -> list[str]:
    """A warning for each sentence that names what your sources give only with a limit, and says more of it than they do,
    quoting the fact (#870). It names one by a term no other fact gives, by two ordinary words no other has, or by one
    beside the very thing the fact denies, as "Took the vision system to production" does. A sentence that says the
    limit, or only what the fact says was done, has none. It never blocks."""
    limited, plain, plain_roots = _limits(sources)
    if not limited:
        return []
    warnings: list[str] = []
    for row in rows:
        if row.lstrip().startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(row):
            read = set_aside_text(sentence)
            if _LIMIT.search(read):
                continue
            rare = {word: root for word in _LIMIT_WORD.findall(read) if (root := _root(_stem(word))) not in plain_roots
                    and len(word) > 1 and word.lower() not in COUNT_STOP}
            clauses = re.split(r"[;,:()]", read)
            label_first = read[len(clauses[0]):len(clauses[0]) + 1] == ":"  # "Skills: Kubernetes" says nothing was done.
            done = [_doings(clause, not i and not label_first) for i, clause in enumerate(clauses)]
            named = {part.strip("+") for term in _novel_terms(read, set(plain), set()) for part in (term, *re.split(r"[-/]", term))}
            content = _roots(read, 4)
            best: tuple[int, str] | None = None
            for fact in limited:
                shared = {word for word, root in rare.items() if root in fact.roots}
                things = {word for word in shared if len(word) > 3 and not any(word in said for said in done)}
                claims_it = any(denied and denied <= content and {rare[word] for word in shared} - denied for denied in fact.denied)
                if not shared & named and len(things) < 2 and not claims_it or best and len(shared) <= best[0]:
                    continue
                # What it says was done with it: in the clause that names it, or the nearest one before that says anything.
                said_done: list[str] = []
                for i, clause in enumerate(clauses):
                    if shared & set(_LIMIT_WORD.findall(clause)):
                        said_done += next((done[j] for j in range(i, -1, -1) if done[j]), [])
                if not claims_it and said_done and all(_root(_stem(word)) in fact.done for word in said_done):
                    continue
                at = min(read.index(word) for word in shared)
                if _disclaimed(read[max(0, at - claims.DENIAL_WINDOW):at], read[at:at + claims.DENIAL_WINDOW], disclaimers):
                    continue
                best = len(shared), fact.said
            if best:
                quoted = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", sentence).split())[:160]
                warnings.append(f"{label} may say more than you did in {quoted!r}, but your sources say {best[1]!r}. "
                                "Say what they do, or, if the line is true now, change that fact.")
    return list(dict.fromkeys(warnings))


def wording_warnings(body: str, kind: str, label: str) -> list[str]:
    """Signs of generic or machine-written prose, and a letter that runs long. Read them; none blocks a draft."""
    warnings = []
    if EM_DASH in body:
        warnings.append(f"{label} uses an em dash, which readers now take as a sign of unedited AI text. Use a comma, colon or full stop.")
    cliches = sorted({m.group(0).lower() for m in CLICHE.finditer(body)})
    if cliches:
        warnings.append(f"{label} uses wording that reads as filler: {', '.join(cliches)}. Say what was built, cut or shipped instead.")
    if kind == "letter":
        words = len(WORD.findall(body))
        if words > LETTER_WORDS_MAX:
            warnings.append(f"Cover letter runs {words} words; keep it under {LETTER_WORDS_MAX}, three or four short paragraphs.")
    return warnings


# #588: a brief names what you don't have on purpose, under its heading for gaps and wherever it has you say so. Only
# plain ways of naming a thing as not held are let by; whatever else is said of it is warned about, as a claim (#615).
GAPS_HEADING = re.compile(r"\W*(?:\d+\W+)?(?:(?:the|your|known|honest|main|likely|other)\s+){0,2}gaps?\b"
                          r"(?!.*\b(?:clos\w+|cover\w*|fill\w*|bridg\w+)\b)", re.I)
# A short line standing alone with no full stop, which some briefs head a section with: "**Questions to expect**". Its
# bold is gone by the time it's read here.
TITLE_LINE = re.compile(r"(?!\s*(?:[-+•#]|\*\s|\d+[.)]\s))[^\n]{1,80}(?<![.!?;,])\s*$")
# One of a brief's terms, set aside while the words around it are read, and a list of them.
_TERM = "\x00"
TERM_LIST = re.compile(rf"{_TERM}(?:\s*(?:[,/&]\s*(?:(?:or|nor|and)\s+)?|\b(?:or|nor|and)\s+){_TERM})*")
# A list ends its clause, or goes on to where or for what: "Nomad and Kubernetes in production". Anything else after it
# is said of its last name, "You haven't used Nomad, and Kubernetes is your strength", and no denial before it covers that.
LIST_ENDS = re.compile(r"\W*(?:$|[.,;:!?)]|\b(?:(?:for|in|on|at|with|before|either|yet|so|but|which)\b|"
                       r"(?:experience|work|tools?|clusters?|models?)\s*(?:$|[.,;:!?)])))", re.I)
_USED = (r"(?:used?|using|touch(?:ed)?|tried|try|had|have|held|hold|known|know|knew|done|do|ran|run|built|build|wrote|written|write|"
         r"shipped|ship|deployed|deploy|learned|learnt|led|made|managed|owned|worked|work|set\s+up|supported|maintained|designed)(?!\s+to\b)")
_NEVER = r"(?:\b(?:not|never)\b|n['’]t\b|\byet\s+to\b)"
_HOW = r"(?:\s+(?:yet|ever|really|actually|personally|formally|directly|professionally))*"
# What may stand between a negative and a term it denies: "haven't used Simulink", "don't claim Simulink". "Don't
# undersell Simulink" and "never stopped using Simulink" deny nothing.
NEGATIVE_WORD = re.compile(rf"{_NEVER}|\b(?:no|without)\b", re.I)
HAD_WITHOUT = re.compile(r"\s+(?:the|a|an|my|our|we|they)\b", re.I)  # "Without Simulink the plant model would have slipped" says it was there.
AFTER_NEGATIVE = re.compile(rf"{_HOW}\s*(?:{_USED}\b|(?:claim|say|imply|mention|name|list|show|include|suggest|any|an?|the|to|with|in|on|for)\b)"
                            r"(?!.*\benough\b)", re.I)
# What denies a term after it: "Simulink, which you haven't used", read with "you" as "I".
NOT_USED = re.compile(rf"\bI(?:\s+have|\s+had|\s+do|\s+did|['’]ve)?\s*{_NEVER}{_HOW}\s+{_USED}\b", re.I)
# What says a denial is only of late, or takes it back: "haven't used it since Lakeshore", "... but have shipped it".
USED_BEFORE = re.compile(
    r"\b(?:lately|recently|since\s+(?!(?:it|the|they|this|that|you|I)\b)\w+|any\s*more|much|often|in\s+(?:a\s+while|years|months)|"
    r"for\s+(?:a\s+while|years|months)|this\s+year)\b|"
    r"\bbut\s+(?:I\s+|you\s+)?(?:have|did|do|can)\b(?!\s+(?:not|never|no)\b)(?:\s+\w+){0,2}?(?:\s+(?:it|one|them|this)\b|\s*(?:[.,;]|$))", re.I)
# What the brief tells you not to say: "don't say you've used Simulink".
NOT_TO_SAY = re.compile(rf"\b(?:do\s+not|don['’]t|never|can['’]t|cannot)\s+(?:claim|say|imply|suggest)\b"
                        rf"(?:(?!{_NEVER}|\b(?:no|only|just|enough)\b)[^.;,:]){{0,40}}$", re.I)
OUTAGE = re.compile(r"\s+(?:outages?|downtime|loss(?:es)?|regressions?|failures?|incidents?)\b", re.I)
# Under a heading for gaps, what may stand before a term that only names it, and after it: "If they ask about Simulink",
# "the posting asks for Simulink", "Simulink experience", "Simulink in production".
NAMES_BEFORE_IT = re.compile(
    r"\W*(?:\d+\W+)?(?:(?:gaps?|missing|not\s+held|on|about|for|re|(?:if|when|where)\s+(?:they|asked|you['’]re\s+asked)\b[^.;,]{0,20}\b(?:about|for|on)|"
    r"(?:(?:the|this)\s+(?:posting|role|job|team|ad)|they(?:['’]ll)?|it)\s+(?:(?:also|may|might|will|could|probably|likely)\s+)*(?:asks?|wants?|needs?|requires?|lists?|mentions?|names?|"
    r"expects?|prefers?|uses?|runs?|calls?)\b(?:\s+(?:for|on|about|someone|you|to|know|have|with|in|of|a|an|the|some|strong|deep|solid|hands-on|"
    r"experience|knowledge|production))*)\W*)?(?:(?:direct|hands-on|formal|embedded|production|professional)\s+)?", re.I)
NAMES_AFTER_IT = re.compile(
    r"(?:\s+(?:experience|exposure|depth|knowledge|skills?|work|certification|clusters?|models?|administration|operations|"
    r"(?P<other>(?!(?:is|are|was|were|has|had|for|in|at|on)\b)[a-z][a-z-]*)))?"
    r"(?:\s+(?:for|in|at|on)\s+(?!(?:my|your|our|years|months|decades)\b)[a-z][a-z-]*(?:\s+(?!(?:since|for|is|was|ran|are)\b)[a-z][a-z-]*){0,2})?"
    r"(?:\s*\((?:a\s+)?(?:required|preferred|plus|optional|listed|nice\s+to\s+have|must[ -]have|gap)\))?"
    r"(?:\s+(?:is|are)\s+(?:also\s+)?(?:listed|required|named|preferred|wanted|asked\s+for|a\s+(?:plus|must))(?:\s+(?:as|in)\s+(?:a|the)\s+\w+)?)?"
    r"\s*(?P<end>$|[.,:;!?(–—-])")
# What says a thing isn't held, in the line that names it.
GAP_SAID = re.compile(
    rf"(?:\bnot|n['’]t)\s+(?:in|on|part\s+of)\s+(?:(?:the|your|my)\s+)?(?:record|fact\s+bank|resume|facts)\b|\b(?:neither|silent|absent|unfamiliar|instead(?!\s+of)|(?:closest|nearest)\s+(?:\w+\s+){{0,3}}is|(?<!nothing\s)(?:lack(?:s|ing)?|missing)|"
    rf"plainly|be\s+plain|"
    rf"none(?=\s*(?:$|[.,;:!)]|(?:on|in|to|yet|of\s+it)\b))|nothing\s+(?:in|on|like)|not\s+(?:something|anything)|learning\s+it|"
    rf"honest(?:ly)?)\b|\bno\s+(?:\w+\s+)?(?:experience|exposure|background|record|work|evidence|mention|history)\b|"
    rf"{_NEVER}{_HOW}\s+(?:{_USED}|say|show|mention|cover|include|name|list|claim)\b|\bin\s+(?:its|their)\s+place\b|"
    rf"\b(?:you|I)(?:['’]d|\s+would)\s+(?:\w+\s+){{0,2}}?learn\b|\b(?:need|have|want|willing|happy|plan)\s+to\s+learn\b|\bnew\s+to\s+(?:you|me)\b|"
    rf"\b(?:is|are|remains?|be)\s+(?:(?:a|an|the|one|your|my)\s+)?(?:\w+\s+){{0,2}}?gaps?\b|^\W*(?:(?:a|an|the|one)\s+)?(?:\w+\s+)?gap\b", re.I)
# What says in the same line that it's held after all: "you ran it", "your clusters cover this", "no gap here".
NO_GAP_AFTER_ALL = re.compile(
    rf"(?<!if )(?<!whether )\b(?:you|I)(?:['’](?:ve|re)|\s+(?:have|had|are|did|do|can))?\s+(?:(?!not\b|never\b)\w+ly\s+)?{_USED}\s+"
    rf"(?:(?:with|on)\s+)?(?:it|this|them|those|both|the\s+clusters)\b|"
    rf"\b(?:cover|offset|fill|clos|meet|answer)(?:s|e|es|ed)?\s+(?:it|this|that|the\s+gap)\b|"
    rf"\b(?:no|not|n['’]t)\s+(?:(?:really|a|an|any|the)\s+){{0,2}}(?:gap|problem|issue|concern|trouble)\b|"
    rf"\b(?:it|this|that)(?:['’]s|\s+is)\s+(?:a\s+|one\s+of\s+)?(?:your|my|strength)\b|\b(?:expert|proficient|fluent|certified|strengths?|years\s+of)\b", re.I)
# A term named as not held in so many words, before it or after it.
GAP_BEFORE = re.compile(
    r"\b(?:nothing|none|no\s+(?:experience|record|mention|evidence|exposure|background|sign))\b[^.;:,]{0,40}\b(?:on|about|with|of|for)\s+$|"
    r"\b(?:need|have|want|willing|happy|plan)\s+to\s+learn\s+$|"
    r"['’]d\s+(?:\w+\s+){0,2}?learn\s+$|\b(?:closest|nearest|similar)\s+(?:(?:thing|experience|match|work)\s+)?to\s+$|"
    r"\b(?:instead\s+of|rather\s+than|in\s+place\s+of)\s+$|\b(?:whether|if)\s+you(?:['’]ve|\s+have)?\s+(?:ever\s+)?"
    rf"{_USED}\s+(?:with\s+)?$", re.I)
GAP_AFTER = re.compile(
    r"\s+(?:(?:experience|work|clusters?|models?)\s+)?(?:(?:is|are)\s+not|isn['’]t|aren['’]t)\s+(?:in|on|part\s+of|something|anything)\b|"
    r"\s+(?:(?:experience|work)\s+)?(?:is|are|remains?|would\s+be)\s+(?:(?:a|an|the|one|your|my)\s+)?(?:\w+\s+){0,2}?(?:gaps?|missing|new\s+to\s+(?:you|me))\b",
    re.I)
# A heading that only says who asks, as one over part of a list of gaps does: "Required", "Nice to have".
ASKED_HEADING = re.compile(r"\W*(?:(?:required|requirements|preferred|nice[ -]to[ -]haves?|must[ -]haves?|tools|technologies)\W*)+", re.I)
_YOU = re.compile(r"\byou\b", re.I)
GAP_ROWS = 6  # How many rows under a term's own line are read for what they say of it.


def _denied_term(before: str, after: str, disclaimers: list[str]) -> bool:
    """Whether a brief's sentence denies the term between `before` and `after`. It's read as the denial of an unsupported
    claim is, and then only where the negative is of holding it (#615)."""
    if NOT_TO_SAY.search(before):
        return True
    before, after = _YOU.sub("I", before), _YOU.sub("I", after)  # "You haven't used it" denies as "I haven't" does.
    right_after = re.match(rf"\W*(?:(?:which|that)\s+)?{NOT_USED.pattern}", after, re.I)
    if not (right_after or _disclaimed(before, after, disclaimers)) or USED_BEFORE.search(after) or OUTAGE.match(after):
        return False
    if _affirmed(f"{before}it{after}", len(before), len(before) + 2, disclaimers):
        return False
    if re.search(r"\bwithout\s+(?:\w+\s+)?$", before, re.I) and HAD_WITHOUT.match(after):
        return False
    if _disclaimed(before, "", disclaimers):
        clause = claims.CLAUSE_BREAK.split(before)[-1]
        negatives = list(NEGATIVE_WORD.finditer(clause))
        # A word the workspace adds to its own list of denials is taken at that, and so are "no" and "without".
        return (not negatives or negatives[-1].group(0).lower() in ("no", "without")
                or bool(AFTER_NEGATIVE.match(clause, negatives[-1].end())))
    return bool(NOT_USED.search(after) or LACK_AFTER.match(after)) and not NEGATIVE.search(before)


def _named_as_gap(before: str, after: str, rest: str, stated: bool = False) -> bool:
    """Whether a line under a brief's heading for gaps only names the term between `before` and `after` as one: alone, as
    what the posting asks for, or with words that say it isn't held. `rest` is what the line, and any line under it, goes on
    to say after its sentence. `stated` is for a line under a further heading that doesn't say gap, which must say so itself."""
    if any(said.search(part) for said in (NO_GAP_AFTER_ALL, USED_BEFORE) for part in (after, rest)):
        return False
    if GAP_BEFORE.search(before) or GAP_AFTER.match(after):
        return True
    named = NAMES_AFTER_IT.match(after)
    if not named or not NAMES_BEFORE_IT.fullmatch(before):
        return False
    said = f"{after[named.start('end'):]} {rest}"
    return not (stated or WORD.search(said) or named.group("other")) or bool(GAP_SAID.search(said))


def _heads_gaps(title: str) -> bool:
    """Whether a heading or a line ending in a colon, inside a brief's section for gaps, still heads some of them: it says
    gap, or not held, or who asks."""
    title = title.strip().rstrip(":").strip()
    if re.search(r"\bgaps?\b", title, re.I):
        return not re.search(r"\b(?:clos|cover|fill|bridg)\w*|\b(?:no|not)\b", title, re.I)
    return bool(ASKED_HEADING.fullmatch(title) or GAP_SAID.search(title) or NAMES_BEFORE_IT.fullmatch(title))


def _beyond_gaps(rows: list[str], terms: set[str], disclaimers: list[str]) -> str:
    """A brief's rows as text, with each of `terms` taken out where the brief names it only as something not held: in a
    sentence that denies it, wherever that stands, or under a heading for gaps, in a line that names it as one (#588), or in
    a list of what not to say (#944)."""
    out = []
    level = 0  # The level of the heading for gaps this row is under, or 0.
    stated = False  # Whether a further heading there ended the list, "Strengths:", so a term must be said to be a gap (#649).
    rows = list(rows)
    for i, (start, end) in _not_said(rows).items():
        rows[i] = rows[i][:start] + WORD.sub(lambda match: "it" if match.group(0) in terms else match.group(0), rows[i][start:end]) + rows[i][end:]
    plain = [_clean_markup(row) for row in rows]
    for i, row in enumerate(rows):
        heading = re.match(r"(#{1,6})\s+(.*)", row)
        names_one = any(match.group(0) in terms for match in WORD.finditer(row))
        if heading and (not level or len(heading.group(1)) <= level):
            level, stated = len(heading.group(1)) if GAPS_HEADING.match(heading.group(2)) else 0, False
        elif _lone_title(rows, i) and not names_one:
            level, stated = (level or 6) if GAPS_HEADING.match(row) else 0, False
        elif level and (heading or TITLE_LINE.match(row) and plain[i].rstrip().endswith(":")):
            stated = not (names_one or _heads_gaps(plain[i]))
        sentences = claims.SENTENCE.split(plain[i])
        for j, sentence in enumerate(sentences):
            found = [match for match in WORD.finditer(sentence) if match.group(0) in terms]
            if not found:
                continue
            under = ""
            if level:
                said = (*sentences[j + 1:j + 1 + GAP_ROWS], *_rows_under(rows, plain, i))
                under = " ".join(part[:claims.DENIAL_WINDOW] for part in said)
            sentences[j] = _without_gaps(sentence, found, disclaimers, under if level else None, stated)
        out.append("\n".join(sentences))
    return "\n".join(out)


def _lone_title(rows: list[str], i: int) -> bool:
    """Whether a brief's row is a short line standing alone, as a section's title written without "#" does."""
    return (bool(rows[i].strip() and TITLE_LINE.match(rows[i])) and (i == 0 or not rows[i - 1].strip())
            and (i + 1 == len(rows) or not rows[i + 1].strip()))


def _rows_under(rows: list[str], plain: list[str], i: int) -> list[str]:
    """What's written under a line that names a term: rows further in than it, or, under a heading or a line in bold, the
    rows up to the next one, and the paragraph after it where that says the term is held. Up to GAP_ROWS of them."""
    title = rows[i].startswith("#") or _lone_title(rows, i)
    depth = len(rows[i]) - len(rows[i].lstrip())
    under: list[str] = []
    for k in range(i + 1, min(len(rows), i + 1 + 2 * GAP_ROWS)):
        row = rows[k]
        if not row.strip():
            continue
        if len(under) == GAP_ROWS or row.startswith("#") or _lone_title(rows, k) or not title and len(row) - len(row.lstrip()) <= depth:
            if not rows[k - 1].strip() and not re.match(r"\s*(?:[-*+•#]|\d+[.)])\s", row) and NO_GAP_AFTER_ALL.search(plain[k][:claims.DENIAL_WINDOW]):
                under.append(plain[k])  # A paragraph after the list that takes its last line back: "You know it well" (#718).
            break
        under.append(plain[k])
    return under


def _without_gaps(sentence: str, found: list[re.Match[str]], disclaimers: list[str], under: str | None, stated: bool = False) -> str:
    """A brief's sentence with "it" for each of the terms `found` in it that it names only as something not held. `under` is
    what its line goes on to say, when it stands under a heading for gaps, and `stated` as in `_named_as_gap`."""
    sentence = sentence.replace(_TERM, " ")
    pieces, spots, at = [], [], 0
    for match in found:
        pieces += [sentence[at:match.start()], _TERM]
        spots.append(match.group(0))
        at = match.end()
    masked = "".join([*pieces, sentence[at:]])
    taken: list[bool] = []
    for group in TERM_LIST.finditer(masked):
        size = group.group(0).count(_TERM)
        before = masked[max(0, group.start() - claims.DENIAL_WINDOW):group.start()].replace(_TERM, "it")
        after = masked[group.end():group.end() + claims.DENIAL_WINDOW].replace(_TERM, "it")
        denied = _denied_term(before, after, disclaimers)
        gap = denied or under is not None and _named_as_gap(before, after, under, stated)
        listed = size > 1 and denied and not LIST_ENDS.match(after)
        taken += [gap] + [gap and not listed] * (size - 1)
    names = iter(zip(spots, taken, strict=True))

    def back(_match: re.Match[str]) -> str:
        name, gone = next(names)
        return "it" if gone else name

    return re.sub(_TERM, back, masked)


# A line under a brief's heading for gaps that opens with one in bold, or with the years of it you don't have, and says no more
# in that sentence. The next sentence denies what's in bold when it's only that: "I don't have that."
_BOLD_GAP = re.compile(r"\s*(?:(?:[-+*•]|\d+[.)])\s+)?(?P<mark>\*\*|__)(?P<gap>[^*_\n]{1,200}?)[.!]?(?P=mark)[.!]?\s+")
_ONLY_DENIES = re.compile(
    r"(?:I|you)\s+(?:(?:still|currently)\s+)?(?:(?:do\s+not|don['’]t)\s+have|(?:have\s+not|haven['’]t|have\s+never|['’]ve\s+never)\s+"
    r"(?:had|held|done|used|led|run|(?:worked|been)\s+(?:with|in|on|under|to)))\s+(?:that|this|it|either|one)"
    r"(?:\s+(?:yet|before))?\s*(?:[.!]+(?=\s|$)|$)", re.I)
_YEARS_LACKED = re.compile(r"\s*(?:(?:[-+*•]|\d+[.)])\s+)?(?:I|you)\s+(?:do\s+not|don['’]t)\s+have\s+(?:the\s+)?\d{1,2}\+?\s+years\s+(?:of|in|with)\s+"
                           r"(?P<gap>(?:[\w/-]+\s+){0,6}?[\w/-]+)\s*(?:[.!]+(?=\s|$)|$)", re.I)
# What takes either back in what the line goes on to say: "I have 8", "I have over 8 years".
_HAS_YEARS = re.compile(rf"\b(?:I|you)(?:['’]ve|\s+have|\s+had)\s+(?:(?:got|over|about|nearly|almost|only|just|done|around)\s+){{0,2}}"
                        rf"(?:more\b|(?:\d+|{'|'.join(sorted(NUMBER_WORDS))})\+?(?=\s*(?:[.,;!]|$)|\s+(?:years|of)\b))", re.I)


# A brief's heading over what not to say, which its prompt asks for: "Don't say", "What not to claim" (#944). Nothing may follow
# but another such verb: "Don't say no to the rota" and "Don't just say" head something else.
_SAYING = r"(?:say(?:ing)?|claim(?:ing)?|imply(?:ing)?|mention(?:ing)?)"
NOT_SAID_HEADING = re.compile(
    rf"\W*(?:\d+\W+)?(?:(?:what|things)\s+)?(?:do\s+not|don['’]t|never|avoid|not\s+to|to\s+avoid)\s+{_SAYING}"
    rf"(?:\s*(?:,|/|\bor\b|\band\b)\s*{_SAYING})*\W*", re.I)
# What a line there says not to say, up to where it turns to something else.
_NOT_SAID = re.compile(r"\s*(?:(?:[-+*•]|\d+[.)])\s+)?(?P<said>.*?)(?=[;:!?(]|\.(?:\W|$)|\s[-–—]+\s|,\s+(?!(?:or|nor|and)\b)|$)")
# What may follow it: more of the list, "IEC 61508 or any other certification", each a name or "any" of a kind, or a denial.
_LISTED_TOO = re.compile(r"\s*(?:(?:or|nor|and)\s+)?(?:any|other|anything|similar|[\w-]*[A-Z0-9][\w/+#.-]*)(?:\s+[\w/+#-]+){0,5}\s*")
_DENIES_IT = re.compile(rf"{_NEVER}|\b(?:no|without|none|nothing|nowhere|unsupported|unproven|silent|lacks?|lacking|missing|gap)\b", re.I)
# One that tells you how to be isn't one: "don't be shy". "Never claim it" is.
_BE_BOLD = re.compile(rf"\W*(?:do\s+not|don['’]t|never)\s+(?!(?:ever\s+)?(?:{_SAYING}|have|use|offer|raise|bring|volunteer)\b)", re.I)
_PARTS = re.compile(r"[.;!?](?=\W|$)|\s[-–—]+\s|[()]")
_YOURS_OR_TOLD = re.compile(r"\b(?:you|your|yours|I|my|mine)\b|^\W*(?:(?:so|and|but)\s+)?(?:do|say|lead|talk|offer|name|bring|point|tell|use|start|open|show|"
                            r"focus|explain|mention|stress|give|make|ask|be)\b", re.I)
# What makes a line there more than a thing not to say: "Don't forget X", "Too little about X", "Lead with X".
_SAID_ANYWAY = re.compile(
    rf"{_NEVER}|\b(?:no|nothing|without|too|less|least|little|few|fewer|only|just|merely|enough|forget|undersell|downplay|instead|rather|but|since|because|unless|"
    r"until|except|so)\b|^\W*(?:do|say|lead|talk|offer|name|bring|point|tell|use|start|open|show|focus|explain|mention|stress|give|make|ask|be)\b", re.I)
_YOU_HELD = re.compile(rf"\b(?:you|I)(?:['’]ve|\s+have|\s+did)?\s+(?:\w+ly\s+)?{_USED}\b", re.I)


def _only_denied(rest: str) -> bool:
    """Whether what follows a thing not to say, up to the end of its line, is nothing, more of the list or a denial, and so
    says nothing for it: "strongest card, lead with it" does (#944)."""
    parts = [part for part in _PARTS.split(rest) if re.search(r"\w", part)]
    items = re.split(r",\s*(?=\S)|\s+(?=(?:or|nor)\s)", parts[0].lstrip(" ,")) if parts and rest.lstrip()[:1] in (",", "(") else []
    if items and all(_LISTED_TOO.fullmatch(item) and not _SAID_ANYWAY.search(item) for item in items):
        parts = parts[1:]
    for part in parts:
        first, *more = re.split(r",\s+|:\s+", part.strip(" ,:-+*•"))
        if not _DENIES_IT.search(first) or _BE_BOLD.match(first) or any(
                _YOURS_OR_TOLD.search(clause) and not _DENIES_IT.search(clause) for clause in more):
            return False
    return True


def _not_said(rows: list[str]) -> dict[int, tuple[int, int]]:
    """Where each line of a brief's list of what not to say names it, by row: "ISO 26262" in "- ISO 26262: the record has
    none." A line that goes on to say you have it, or that isn't only a thing not to say, has no place here."""
    found: dict[int, tuple[int, int]] = {}
    depth: int | None = None  # How far in the list's lines stand, -1 before the first, or None outside such a section.
    for i, row in enumerate(rows):
        if not row.strip():
            continue
        if row.startswith("#") or _lone_title(rows, i) or TITLE_LINE.match(row) and row.rstrip().endswith(":"):
            depth = -1 if NOT_SAID_HEADING.fullmatch(row.lstrip("# ")) else None
            continue
        if depth is None:
            continue
        first, indent = depth < 0, len(row) - len(row.lstrip())
        depth = indent if first else depth
        if indent != depth or not first and not re.match(r"\s*(?:[-+*•]|\d+[.)])\s", row):
            continue  # Under a line, or a paragraph after the list: what's said there is said.
        said = _NOT_SAID.match(row)
        after = [part[:claims.DENIAL_WINDOW] for part in (row[said.end():] if said else "", *_rows_under(rows, rows, i))]
        rest = " ".join(after)
        if said and not _SAID_ANYWAY.search(said["said"]) and all(map(_only_denied, after)) and not any(
                held.search(rest) for held in (NO_GAP_AFTER_ALL, USED_BEFORE, _HAS_YEARS, _YOU_HELD)):
            found[i] = said.span("said")
    return found


def _denied_gaps(given: str, text: str, patterns: list[str]) -> tuple[str, list[str]]:
    """A brief's text with "it" for each unsupported claim that a line under its heading for gaps denies only in its next
    sentence, "**ISO 26262.** I haven't done that.", or denies some years of, and the words of those claims (#882). `given`
    is the text before its bold was taken out. A claim with no such denial after it, or anywhere else, is left. A line that
    a list of what not to say names one in denies it too (#944)."""
    rows, plain = given.splitlines(), text.splitlines()
    if len(rows) != len(plain):
        return text, []
    denied: list[str] = []
    for i, (start, end) in _not_said(plain).items():
        said = plain[i][start:end]
        for pattern in patterns:
            denied += [match.group(0) for match in mentions(pattern, said) if match.group(0)]
            said = _without_mentions(pattern, said, "it")
        plain[i] = plain[i][:start] + said + plain[i][end:]
    level = 0  # The level of the heading for gaps this row is under, or 0.
    for i, row in enumerate(rows):
        heading = re.match(r"(#{1,6})\s+(.*)", row)
        lone = _lone_title(rows, i)
        if heading or lone or level and TITLE_LINE.match(row) and plain[i].rstrip().endswith(":"):
            title = heading.group(2) if heading else plain[i]
            if GAPS_HEADING.match(title):
                level = level or (len(heading.group(1)) if heading else 6)
            elif lone or heading and len(heading.group(1)) <= level or not _heads_gaps(title):
                level = 0
            continue
        bold = _BOLD_GAP.match(row) if level else None
        denial = _ONLY_DENIES.match(row, bold.end()) if bold else None
        found = bold if denial else _YEARS_LACKED.match(row) if level else None
        if found is None or NEGATIVE_WORD.search(found["gap"]):
            continue
        rest = " ".join(part[:claims.DENIAL_WINDOW] for part in (row[(denial or found).end():], *_rows_under(rows, plain, i)))
        if any(said.search(rest) for said in (NO_GAP_AFTER_ALL, USED_BEFORE, _HAS_YEARS)):
            continue
        gap = matchable(found["gap"])
        spans = [match.group(0) for pattern in patterns for match in mentions(pattern, gap) if match.group(0)]
        if spans and gap in plain[i]:
            denied += spans
            plain[i] = plain[i].replace(gap, "it", 1)
    return "\n".join(plain) if denied else text, denied


_LIST_NUMBER = re.compile(r"[ \t]*(\d{1,2})[.)](?=[ \t]+\D)")


def _unnumbered(text: str) -> str:
    """A brief without the numbers its lists are marked with, which count nothing. A marker is 1, or the one after the last:
    any other number that starts a line, as where a sentence was cut across two, is still a figure."""
    lines, last = [], 0
    for line in text.split("\n"):
        marker = _LIST_NUMBER.match(line)
        if marker and int(marker[1]) in (1, last + 1):
            last = int(marker[1])
            line = line[marker.end():]
        lines.append(line)
    return "\n".join(lines)


def check_brief(text: str, cfg: dict[str, Any], sources: str, company: str = "", title: str = "", posting: str = "",
                gaps: bool = True) -> tuple[list[str], list[str]]:
    """Check an interview prep brief.

    It's private notes, so it has no name or contact line to match, and it may repeat what the posting
    says. What it has you say still has to be true: nothing confidential, no unsupported claim, and no
    number that neither the fact bank nor the posting holds. A link is blocked too, since a posting
    could try to have one passed along to you. `gaps` is whether a gap may be denied in the sentence after it.
    """
    errors: list[str] = []
    warnings: list[str] = []
    guard = cfg["guard"]
    errors += disguises(text, "Brief")
    given = text
    text, sources, company, title, posting = (matchable(part) for part in (text, sources, company, title, posting))
    title_as_given = title  # As given: a placeholder is looked for past the whole of a long title too.
    company, title = _as_name(company, NAME_WORDS["company"]), _as_name(title, NAME_WORDS["title"])

    errors += _confidential_errors(text, blocked_patterns(cfg), "Brief")

    said, denied_next = _denied_gaps(given, text, guard["unsupported"]) if gaps else (text, [])
    unsupported, disclaimed = _unsupported(said, guard["unsupported"], disclaimer_patterns(guard), "Brief")
    twice, disclaimed = denials(said, disclaimed, "Brief", disclaimer_patterns(guard), unsupported)
    unsupported += twice
    errors += unsupported
    disclaimed += denied_next

    body = set_aside(set_aside(text, company), title)
    for span in disclaimed:
        body = body.replace(span, " ")
    own = own_links(sources)
    for line in (line.strip() for line in body.splitlines()):
        if link(line, own):
            errors.append(f"Brief contains a link or web address: {line[:120]!r}")
        placeholder = _unfilled(line, title_as_given)
        if placeholder:
            errors.append(f"Brief has an unfilled placeholder: {placeholder!r}")

    known = without_contact(sources) + "\n" + posting
    errors += number_errors("Brief", _unnumbered(body), known, "that aren't in the fact bank or the posting")
    # A denial's numbers are the line under "Unsupported" it denies, or the posting's (#284, #326).
    denied = [(span, set_aside(set_aside(span, company), title)) for span in dict.fromkeys(disclaimed)]
    errors += denial_errors("Brief", denied, guard["unsupported"], unsupported_text(cfg), posting)

    elsewhere = figures_elsewhere(_unnumbered(body), known, "Brief")
    errors += dict.fromkeys(found.said for found in elsewhere if found.blocks)
    warnings += dict.fromkeys(found.said for found in elsewhere if not found.blocks)

    # A term from the posting alone is a requirement, not something you can claim. A figure is judged above, so the O of 4O is none.
    body = "\n".join(map(figures.without, body.splitlines()))
    plain = "\n".join(_clean_markup(line) for line in body.splitlines())
    allowed = vocabulary(f"{company} {title}") | {w.lower() for w in guard.get("ordinary_words", [])}
    held = _words_on_record(cfg, sources, unsupported_text(cfg))
    unclaimed = _novel_terms(plain, held, allowed)
    if unclaimed:
        unclaimed = _novel_terms(_beyond_gaps(body.splitlines(), set(unclaimed), disclaimer_patterns(guard)), held, allowed)
    asked_for = vocabulary(posting)
    from_posting = [term for term in unclaimed if term.lower().strip("+") in asked_for]
    from_nowhere = [term for term in unclaimed if term not in from_posting]
    if from_posting:
        warnings.append(f"Named in the posting but not in your fact bank, so make sure the brief treats them as gaps: {', '.join(from_posting[:15])}")
    if from_nowhere:
        warnings.append(f"Brief names terms that aren't in your fact bank or the posting: {', '.join(from_nowhere[:15])}")
    return errors, warnings


# Advice about a stretch is shown as checked (#579), so it's held to what a draft is held to rather than a private brief:
# what follows reads it the way check_text reads an answer to an application's question, and every line under
# "Unsupported" is a claim it may only deny, worded however it's worded (r4 adversarial 1).
ADVICE_LABEL = "Advice"
# A clause that only says what the posting asks for, as in "the posting asks for ROS 2" or "which this role is built
# around: it asks you to manage a team". It claims nothing of yours, so the posting's own terms and numbers may stand in
# it, as long as no clause beside it says you have them.
POSTING_CLAUSE = re.compile(
    r"^\W*(?:(?:which|that|and|but|as|since|while|where|because|though|so)\s+)?"
    r"(?:(?:the|this|that|its)\s+(?:posting|role|job|position|listing|employer|ad)\b"
    r"|(?:it|they)\s+(?:asks?|wants?|needs?|requires?|lists?|expects?|calls?\s+for|seeks?|names?|is\s+built|are\s+built)\b)",
    re.I)
ASKED_OF_YOU = re.compile(r"\b(?:asks?|wants?|needs?|requires?|expects?)\s+(?:you|someone|a\s+candidate)\s+to\b", re.I)
ADVICE_PERSON = re.compile(r"\b(?:you|your|yours|you['’](?:ve|re|d|ll)|i|my|me|we|our)\b", re.I)
ADVICE_CLAUSE_BREAK = re.compile(r"[.;:!?—–]+|,\s+")
# The words of a line under "Unsupported" that say nothing of what it's about.
UNSUPPORTED_STOP = frozenset((
    "a", "an", "the", "and", "or", "of", "for", "in", "on", "at", "to", "by", "with", "from", "into", "any", "all", "other",
    "others", "than", "such", "as", "including", "include", "includes", "without", "new", "evidence", "so", "don't", "dont",
    "claim", "work", "experience", "years", "year", "using", "use", "used"))
# What a line under "Unsupported" ends with that says what is held, as "beyond writing code under review".
UNSUPPORTED_EXCEPT = re.compile(r"\b(?:beyond|except|other\s+than|outside(?:\s+of)?|apart\s+from)\b.*", re.I | re.S)
UNSUPPORTED_ALTERNATIVES = re.compile(r",|;|\(|\)|\bor\b|\band\b|\bincluding\b|\bsuch\s+as\b|\be\.g\.", re.I)
UNSUPPORTED_SUFFIXES = ("ications", "ication", "ations", "ation", "ments", "ment", "ings", "ing", "ers", "er", "ies", "es",
                        "ed", "s", "e", "y")
# Other words for what a line under "Unsupported" names, by the stem of its word, so "led a team of engineers" is the
# claim "People management or hiring" denies. Past tenses only for a verb as common as "lead": "lead with" is advice.
# "Run" is no managing where it's how often a thing runs, "140 automated tests, run nightly" (#910).
_RUN = (r"runs?(?!\s+(?:nightly|daily|hourly|weekly|monthly|overnight|automatically|unattended|(?:on\s+)?(?:every|each)\s+"
        r"(?:night|day|hour|week|month|commit|build|push|change|merge|release))\s*(?:$|[,.;:)]|(?:on|in|at|against|across|with|as)\s+))")
UNSUPPORTED_FAMILY = {
    "manag": rf"manag\w*|supervis\w*|led|ran|{_RUN}|headed|oversaw|oversee\w*|direct\s+reports?",
    "peopl": r"peopl\w*|persons?|engineers?|staff|teams?|reports|hires|employees|developers|groups?|managers?",
    "hir": r"hir(?:e|es|ed|ing)|recruit\w*",
}


def _unsupported_stem(word: str) -> str:
    for _ in range(2):
        for suffix in UNSUPPORTED_SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                word = word[:-len(suffix)]
                break
    return word


def _things_named(line: str) -> list[list[str]]:
    """The words of each thing a line under "Unsupported" names, less those that say nothing of what it's about."""
    found = []
    for part in UNSUPPORTED_ALTERNATIVES.split(UNSUPPORTED_EXCEPT.sub("", line)):
        words = [word for word in re.findall(r"[\w+#][\w+#.-]*[\w+#]|\w", part) if word.lower() not in UNSUPPORTED_STOP
                 and (len(word) >= 3 or any(ch.isdigit() for ch in word))]
        if words:
            found.append(words)
    return found


def _unsupported_pattern(word: str) -> str:
    """The pattern for a word of a line under "Unsupported": as written for a name with a digit or a mark in it, and
    otherwise its stem with any ending, and the others of its family."""
    low = word.lower()
    if any(ch.isdigit() for ch in low) or not low.isalpha():
        return rf"(?<![\w+]){re.escape(word)}(?![\w+])"
    stem = _unsupported_stem(low)
    family = UNSUPPORTED_FAMILY.get(stem)
    return rf"\b(?:{stem}\w*{'|' + family if family else ''})\b"


def unsupported_alternatives(line: str) -> list[list[str]]:
    """What a line under "Unsupported" names, as patterns: one list for each thing it names, whose patterns must all be
    found in a sentence for the sentence to be about it. "People management or hiring" names two things, "people
    management" and "hiring"; "Medical device software standards beyond writing code under review" one, without the
    part it holds."""
    return [[_unsupported_pattern(word) for word in words] for words in _things_named(line)]


def _posting_clauses(text: str) -> str:
    """The text with each clause that only says what the posting asks for blanked, rows and places kept. Only where
    every other clause of its sentence that speaks of you is a negative one: "The posting asks for X, which you have"
    says you have it."""
    out = list(text)
    for sentence in re.finditer(r"[^.!?\n]+[.!?]*", text):
        start = sentence.start()
        pieces = []
        at = 0
        body = sentence.group(0)
        for cut in ADVICE_CLAUSE_BREAK.finditer(body):
            pieces.append((at, cut.start()))
            at = cut.end()
        pieces.append((at, len(body)))
        asking = [(a, b) for a, b in pieces if POSTING_CLAUSE.search(body[a:b])
                  and not ADVICE_PERSON.search(ASKED_OF_YOU.sub(" ", body[a:b]))]
        if not asking:
            continue
        others = [body[a:b] for a, b in pieces if (a, b) not in asking]
        if any(ADVICE_PERSON.search(other) and not NEGATIVE.search(other) for other in others):
            continue
        for a, b in asking:
            out[start + a:start + b] = " " * (b - a)
    return "".join(out)


def _claimed(text: str, patterns: list[str], disclaimers: list[str]) -> bool:
    """Whether a sentence of `text` that holds every one of `patterns` makes the claim rather than denying it, as the
    checks read a denial of a claim under "Unsupported": "never failed to" and the like make it. Each is read for itself,
    and one that's only ever denied there denies the whole: "You have not managed people, but the team was that size"
    says nothing was managed (#869)."""
    def made(sentence: str, pattern: str) -> bool:
        errors, denied = _unsupported(sentence, [pattern], disclaimers, ADVICE_LABEL)
        return bool(errors or denials(sentence, denied, ADVICE_LABEL, disclaimers, errors)[0])
    for sentence in claims.SENTENCE.split(text):
        try:
            if all(mentions(pattern, sentence) for pattern in patterns) and all(made(sentence, pattern) for pattern in patterns):
                return True
        except re.error:
            continue
    return False


_LISTED_NAME = r"(?!I\b|We\b)[A-Z][\w+#-]*"
_NAMES_LISTED = re.compile(rf"\b{_LISTED_NAME}(?:(?:,\s+(?:(?:or|nor|and)\s+)?|\s+(?:or|nor|and)\s+){_LISTED_NAME})+")


def _alone_in_lists(text: str, term: str) -> str:
    """The text with each list of names that holds `term` cut to it, so "I have not used Protobuf, Arrow or MCAP" denies
    each as it would alone."""
    return _NAMES_LISTED.sub(lambda m: term if term in re.split(r"[\s,]+", m.group(0)) else m.group(0), text)


# What's said about a line under "Unsupported" rather than what it names: a note in brackets, "(he contributed to
# planning)", unless it only gives names, "(ISO 26262)", and what's held all the same, "although I have managed ITAR data".
_LINE_ASIDE = re.compile(r"\((?P<said>[^()]*)\)?|\b(?:although|though)\b.*", re.I | re.S)
_SOMEONE_ELSES = re.compile(r"\b(?:someone\s+else|others|another)\b", re.I)
_ONLY_PLANNED = re.compile(r"\b[\w-]+\s+(?:plans?|proposals?)\b", re.I)  # "Wrote the rollout plan" rolled nothing out.
# What a clause of a draft doesn't claim, from here to its end: what it denies, wants, or applies for. The assay reads a
# denial only from the words right before a claim, and a warning on "I have not worked in aerospace or defense" is noise.
_UNCLAIMED = re.compile(rf"(?:{_DENIES.pattern}|\b(?:no|nor|neither|without|would|want\s+to|hope\s+to|rather\s+than|applying\s+for|"
                        r"writing\s+about)\b).*", re.I | re.S)
_CLAUSE_OF_ITS_OWN = re.compile(r"([;:()]|\b(?:but|however|while|whereas|although|though|which|where|I|we)\b|"
                                r"\band\b(?=\s+(?:my|led|ran|built|\w+ed)\b))", re.I)
NEAR_WORDS = 5  # How many other words may stand among those that make a claim: "reproduced hard field failures in a simulation".


def _names_only(text: str | None) -> bool:
    """Whether every word of a text is a name, "ISO 26262", or joins them."""
    return bool(text) and all(re.search(r"[A-Z\d]", word) or word in ("and", "or") for word in re.findall(r"[\w+#.-]+", text or ""))


def _named_pattern(word: str, words: list[str]) -> str:
    """The pattern for one of `words`, what a line names. A name is only itself: CAPA is no capability. So is someone, and
    beside someone a verb is what was done: the "managers" of "Managing managers" aren't managing."""
    agent = re.compile(r"[a-z]+ers?", re.I)
    if word.isupper() or len(words) > 1 and agent.fullmatch(word):
        return rf"\b{re.escape(word)}\b"
    pattern = _unsupported_pattern(word)
    return rf"(?!\w+ers?\b){pattern}" if any(agent.fullmatch(other) for other in words) else pattern


@functools.lru_cache(maxsize=256)
def _things_unsupported(line: str) -> tuple[tuple[str, ...], ...]:
    """What a line under "Unsupported" names, as a draft is read for it: the patterns of each thing, as
    unsupported_alternatives() gives them, less what's only said about the line, and less a thing named by one ordinary
    word, "Materials" or "Domain", which true lines use too. A name, "TwinCAT", counts alone, and so does a word with
    others for it, as "hiring" has "recruited"."""
    line = _LINE_ASIDE.sub(lambda m: f", {m['said']}" if _names_only(m["said"]) else " ", line).strip()
    opens = re.match(r"[\w+#.-]*", line)[0]  # type: ignore[index]
    found = []
    for words in _things_named(line):
        name = any(ch.isupper() or ch.isdigit() for ch in words[0][1:]) or words[0][0].isupper() and words[0] != opens
        if len(words) > 1 or name or _unsupported_stem(words[0].lower()) in UNSUPPORTED_FAMILY:
            found.append(tuple(_named_pattern(word, words) for word in words))
    return tuple(found)


def _near(sentence: str, patterns: tuple[str, ...]) -> bool:
    """Whether a word of its own for each pattern stands among the same few of the sentence."""
    starts = [m.start() for m in re.finditer(r"\S+", sentence)]
    at = [sorted({bisect.bisect_right(starts, m.start()) for m in mentions(pattern, sentence)}) for pattern in patterns]
    for first in sorted({i for found in at for i in found}):
        taken: set[int] = set()
        for found in at:
            k = next((i for i in found[bisect.bisect_left(found, first):] if i not in taken), None)
            if k is None or k > first + len(patterns) + NEAR_WORDS:
                break
            taken.add(k)
        else:
            return True
    return False


# The reader's hiring, "Dear Hiring Manager" and "your hiring team", and people already hired, "trained new hires", claim
# no hiring of yours. "Was the hiring manager", "I served as your hiring manager" and new hires you did anything with but
# teach may, so they're read.
_THEIR_HIRING = re.compile(
    r"(?:^\W*(?:dear|to|attn|attention|hello|hi)\b[^\w\n]*(?:the\s+|our\s+)?|(?<!\bas )(?<!\bwas )(?<!\bam )(?<!\bbeen )\byour\s+"
    r"|\b(?:speak|talk|meet|connect|chat)(?:ing)?\s+(?:(?:with|to)\s+)?the\s+)"
    r"hiring\s+(?:manager|team|committee|panel)s?\b", re.I)
_NEW_HIRES = re.compile(r"\bnew\s+hires?\b", re.I)
_CHOSE_THEM = re.compile(r"\b(?:interview(?:ed|ing)|select(?:ed|ing)|chose|choosing|picked|approved|screened|brought|bringing|made|making|"
                         r"add(?:ed|ing)|sourced|found|signed|recruit\w*|hired|hiring)\b", re.I)
_TAUGHT_THEM = re.compile(r"\b(?:train|onboard|mentor|teach|coach|guid|show|read|welcom)(?:e?d|ing|s)?\b|\b(?:taught|guide|welcome)\b", re.I)


def unsupported_warnings(rows: Iterable[str], unsupported: str, label: str, set_aside_text: Callable[[str], str],
                         disclaimers: list[str], blocked: list[str]) -> list[str]:
    """A warning for each sentence of a draft that claims what a line under "Unsupported" names by its words, quoting the
    line, where no pattern under [guard] caught it (#869). They're read as Claude's advice about a stretch is, and the
    match is loose, so it never blocks. `blocked` holds the errors for sentences a pattern did catch."""
    named = [(line, things) for line in dict.fromkeys(unsupported.splitlines()) if (things := _things_unsupported(line))]
    warnings: list[str] = []
    for row in rows if named else ():
        if row.startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(row):
            read = _THEIR_HIRING.sub(" ", _ONLY_PLANNED.sub(" ", set_aside_text(sentence)))
            if _TAUGHT_THEM.search(read) and not _CHOSE_THEM.search(read):
                read = _NEW_HIRES.sub(" ", read)
            if _SOMEONE_ELSES.search(read) or any(repr(sentence.strip()[:140]) in error for error in blocked):
                continue
            read = "".join(_UNCLAIMED.sub("", part) for part in _CLAUSE_OF_ITS_OWN.split(claims.NOT_A_NEGATIVE.sub(" ", read)))
            line = next((line for line, things in named if any(
                _claimed(read, list(patterns), disclaimers) and _near(read, patterns) for patterns in things)), None)
            if line is not None:
                quoted = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", sentence).split())[:160]
                warnings.append(f"{label} may claim what you've ruled out in {quoted!r}, but your sources say {line[:120]!r} is "
                                "unsupported. Take the claim out, or say plainly that you haven't done it.")
    return list(dict.fromkeys(warnings))


# What's said to be still to come, beside the month it was to come by: "expected June 2026", "anticipated graduation: Jun
# 2026", "June 2026 (expected)", "in progress, June 2026". A month it's in progress since, or a range to the present, is a
# start, and "the expected June 2026 date" is another thing's (#880).
_DUE = r"(?:expected|anticipated|in\s+progress)"
_DUE_BY = rf"(?:(?P<month{{0}}>{_MONTH})\.?,?\s+|(?P<number{{0}}>0?[1-9]|1[0-2])/)?(?P<year{{0}}>(?:19|20)\d\d)"
OVERDUE = re.compile(rf"(?<!the\s)\b{_DUE}[\s:,(–—-]{{1,4}}(?:to\s+(?:graduate|finish|complete)\s+)?"
                     r"(?:(?:graduation|completion|graduating|completing|finishing)\b[\s:,]*)?"
                     rf"(?:(?:date|in|by)\b[\s:,]*)?{_DUE_BY.format(1)}(?=\s*(?:$|[).,;:|·•\]*]))(?!\s*[–—-])"
                     rf"|(?<!since\s)(?<!from\s)(?<!–\s)(?<!–)\b{_DUE_BY.format(2)}[\s:,(]{{1,3}}(?:{_DUE})\b(?=\s*(?:$|[).,;:|·•\]*]))", re.I)


# What makes such a line one of a degree or a course, and not of work, "the launch anticipated by Mar 2020". Or a heading above it does.
_STUDY = re.compile(rf"{SCHOOLING.pattern}|(?i:\b(?:(?<!of\s)courses?|coursework|degree|diploma|certificat\w*|certified|credentials?|licen[cs]es?|"
                    r"bachelor['’]?s|master['’]?s|associate['’]s|doctorate|graduat\w+|education|bootcamp|apprenticeship)\b)")


def overdue_warnings(text: str, label: str, today: date) -> list[str]:
    """A warning for each line of a degree or a course that's still expected by a month that has passed `today` (#880)."""
    warnings: list[str] = []
    headings: dict[int, bool] = {}  # Whether each heading the row is under names one, by its level.
    for row in text.splitlines():
        study = bool(_STUDY.search(row))
        if row.startswith("#"):
            level = len(row) - len(row.lstrip("#"))
            # The first is your name, "Alex Rivera, M.S."
            headings = {**{above: named for above, named in headings.items() if above < level}, level: study and level > 1}
        if not study and not any(headings.values()):
            continue
        for found in OVERDUE.finditer(row):
            year = int(found["year1"] or found["year2"])
            month = int(found["number1"] or found["number2"] or _month_number(found["month1"] or found["month2"], 12))
            if (year, month) < (today.year, today.month):
                quoted = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", row).split())[:160]
                warnings.append(f"{label} says {' '.join(found.group(0).split())!r} in {quoted!r}, which has passed. Say it's done if it is, "
                                "or change the date" + ("." if label == "Answer" else ", and do the same in your master resume or letter, "
                                                        "which each new draft starts from."))
                break
    return list(dict.fromkeys(warnings))


# What says a lack is your own: "I have not ...", or a line of a resume that opens with one, "Not certified to ...", as far as
# the clause goes. Or after the thing itself, "ISO 26262 was a plus there, and I have not done it".
_NOT_DONE_YET = (r"(?:(?:have|had|did|do|was|am|can|could)\s+(?:not|never)|(?:have|had|did|do|was|ca|could)n['’]t|cannot|never|lack(?:ed|s)?|"
                 r"have\s+no|had\s+no)\b(?!\s+only\b)")
_OWN_LACK = re.compile(rf"(?:^\W*(?:(?:I|we)\s+)?(?:{_NOT_DONE_YET}|not\b(?!\s+only\b)|no\b|lacking\b)|\b(?:I|we)\s+(?:\w+ly\s+)?{_NOT_DONE_YET})", re.I)
# What a denial says was held to and not lacked: "Did not let ISO 26262 slip", "Not new to ISO 26262".
_NO_LACK = re.compile(r"\s*(?:once\s+|\w+ly\s+)?(?:be(?:en)?\s+(?:faulted|matched|beaten)|new\s+to|afraid|unfamiliar|"
                      r"(?:let|lost|lose|broken?|left|leave|forgot(?:ten)?|forget|allow|miss|fail|skip|slip|drop|lapse|neglect|overlook|compromis|violat|breach|"
                      r"ignor|relax|waiv|sacrific|doubt|hesitat)(?:e|ed|ped|ing)?)\b", re.I)
_LACK_ENDS = re.compile(r"[;:.!?]|\b(?:who|whose|that|which|but|because|since|although|though|while|after|before)\b|,\s", re.I)
_LACKED_AFTER = re.compile(rf"^[^;:.]{{0,80}}?\b(?:I|we)\s+{_NOT_DONE_YET}(?:\s+[\w'’]+){{1,3}}?\s+(?:it|that|one)\b", re.I)
# "No ISO 26262 work was needed" is no lack of yours, and "No ISO 26262 experience" is.
_NO_OPENS = re.compile(r"^\W*no\b", re.I)
_LACK_IS_ALL = re.compile(r"^\W*(?:(?:formal|direct|hands-on|prior|certified|professional)\s+)?"
                          r"(?:(?:certification|experience|training|background|exposure|work|knowledge|credentials?)\s*)?(?:yet|so\s+far|to\s+date)?\W*$", re.I)
LACK_REACH = 160


def gap_warnings(rows: Iterable[str], patterns: list[str], unsupported: str, label: str, blocked: list[str]) -> list[str]:
    """A warning for each sentence of a resume that says you haven't done something under "Unsupported" (#927), by its pattern
    under [guard] or the words of its line. It tells the employer only what's missing. A sentence that claims it is in
    `blocked`, and one that says it of someone else, or only names it, is left alone."""
    things = [named for line in dict.fromkeys(unsupported.splitlines()) for named in _things_unsupported(line)]

    def names_one(text: str) -> int:
        """Where the text's first thing under "Unsupported" ends, or 0."""
        ends = [found.end() for pattern in patterns if (found := _first_mention(pattern, text)) and found.group(0).strip()]
        return min(ends) if ends else len(text) if any(_near(text, named) for named in things) else 0

    warnings: list[str] = []
    for row in rows:
        if row.startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(row):
            said = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", sentence)
            own = _OWN_LACK.search(said)
            if own is None or _NO_LACK.match(said, own.end()) or any(repr(sentence.strip()[:140]) in error for error in blocked):
                continue
            after = said[own.end():own.end() + LACK_REACH]
            stop = _LACK_ENDS.search(after)
            after = after[:stop.start()] if stop else after
            ends = names_one(after)
            if ends and _NO_OPENS.match(own.group(0)) and not _LACK_IS_ALL.match(after[ends:]):
                ends = 0
            if not ends:
                before = max(0, own.start() - LACK_REACH)
                at = names_one(said[before:own.start()])
                ends = at if at and _LACKED_AFTER.match(said[before + at:own.end() + LACK_REACH]) else 0
            if ends:
                quoted = " ".join(said.split())[:160]
                warnings.append(f"{label} says what you haven't done in {quoted!r}. A resume is for what you have done, so take that out.")
    return list(dict.fromkeys(warnings))


def check_advice(text: str, cfg: dict[str, Any], sources: str, company: str = "", title: str = "", posting: str = "",
                 facts: str | None = None) -> list[str]:
    """Why a sentence of Claude's advice about a stretch can't be shown as checked, or nothing when it can (#579).

    Everything check_brief blocks, and what a draft blocks that a brief only warns about: a term neither the fact bank
    nor the posting uses; a term only the posting uses, unless the sentence denies it; a number the fact bank doesn't
    hold; and anything a line under "Unsupported" names, read as its words and their family rather than only by the
    patterns under [guard], unless the sentence denies it. A clause that only says what the posting asks for claims
    nothing, so the posting's terms and numbers may stand there."""
    errors = list(check_brief(text, cfg, sources, company, title, posting, gaps=False)[0])
    guard = cfg["guard"]
    disclaimers = disclaimer_patterns(guard)
    plain_text, plain_sources, plain_company, plain_title, plain_posting = (
        matchable(part) for part in (text, sources, company, title, posting))
    plain_company = _as_name(plain_company, NAME_WORDS["company"])
    plain_title = _as_name(plain_title, NAME_WORDS["title"])
    yours = _posting_clauses(set_aside(set_aside(plain_text, plain_company), plain_title))
    unsupported_lines = unsupported_text(cfg, facts)
    vocab = _words_on_record(cfg, plain_sources, unsupported_lines)
    allowed = vocabulary(f"{plain_company} {plain_title}") | {w.lower() for w in guard.get("ordinary_words", [])}
    held_numbers = f"{without_contact(plain_sources)}\n{matchable(unsupported_lines)}"
    errors += [found.said for found in figures_elsewhere(yours, held_numbers, ADVICE_LABEL, lambda said: _novel_terms(said, vocab, allowed)) if found.blocks]
    plain = "\n".join(_clean_markup(NUMBER.sub(" ", figures.without(line))) for line in yours.splitlines())
    novel = _novel_terms(plain, vocab, allowed)
    asked_for = vocabulary(plain_posting)
    nowhere = [term for term in novel if term.lower().strip("+") not in asked_for]
    if nowhere:
        errors.append(f"{ADVICE_LABEL} names terms neither your fact bank nor the posting uses: {', '.join(nowhere[:15])}")
    from_posting = [term for term in novel if term not in nowhere]
    from_posting += _borrowed_terms(plain, plain_posting, vocab, allowed, novel) if plain_posting else []
    claimed_terms = [term for term in dict.fromkeys(from_posting)
                     if _claimed(yours, [rf"(?<![\w+]){re.escape(term)}(?![\w+])"], disclaimers)]
    if claimed_terms:
        errors.append(f"{ADVICE_LABEL} claims terms only the posting uses: {', '.join(claimed_terms[:15])}")
    # A line under "Unsupported" may lend its numbers only to a denial of it, as "no ISO 26262 work": anywhere else the
    # line's words are a claim, held below.
    errors += number_errors(ADVICE_LABEL, yours, held_numbers, "not in the fact bank")
    for line in dict.fromkeys(unsupported_lines.splitlines()):
        if any(_claimed(yours, patterns, disclaimers) for patterns in unsupported_alternatives(line)):
            errors.append(f"{ADVICE_LABEL} makes a claim your fact bank lists as unsupported: {line[:120]!r}")
    return list(dict.fromkeys(errors))


# What reads as yours in the one line Claude gives with a verdict, and what says the clause is about the posting instead.
_REASON_YOURS = re.compile(r"\b(?:your|you(?:['’]ve|\s+have|\s+(?:led|ran|built|managed|held|hold|own|owned|did|worked|shipped|spent|were|are|bring)))\b", re.I)
_REASON_BREAK = re.compile(r"[.;:!?—–]+|,\s+(?=(?:but|and\s+(?:the|it|this|its)|while|though|so|which|yet)\b)"
                           r"|\s+(?=(?:but|while|though|whereas|yet|than|against)\s)")
_REASON_ASKED = re.compile(r"\b(?:asks?|wants?|needs?|requir\w+|expects?|calls?\s+for|core|role|job|posting|unsupported|gaps?|short"
                           r"|outside|only|excludes?|rules?\s+out)\b", re.I)
# "Your time at Quillmesh is what they ask for" claims the first half, whatever the second says.
_REASON_VERB = re.compile(r"\s(?=(?:is|are|was|were|match\w*|fits?|meets?|covers?)\s)")
# A name after "at", and not "at Staff level" or "at Series B startups".
_REASON_NAME = (r"([A-Z][\w&+'’-]*(?:\s+(?:(?:of|and|the|&)\s+)?[A-Z][\w&+'’-]*)*)"
                r"(?![\w&+'’-]|\s+[A-Z]|\s+(?:level|scale|stage|size|compan|startup|firm|employer))")
_REASON_EMPLOYER = re.compile(rf"\b(?:at|(?:years|time|tenure|stint|days|worked|working|work)\s+(?:with|for))\s+{_REASON_NAME}")


def _longer_name(said: str, found: re.Match[str], record: str) -> bool:
    """Whether words found in `said` only start a name the record has, as "Control Studio" isn't the "Controls" that a
    line under "Unsupported" names."""
    after = re.match(r"\s+[A-Z]\w+", said[found.end():])
    return bool(after) and re.sub(r"\s+", " ", f"{found[0]}{after[0] if after else ''}").casefold() in record


def check_reason(text: str, cfg: dict[str, Any], sources: str, company: str = "", facts: str | None = None) -> list[str]:
    """Why the reason Claude gave with a verdict isn't shown, or nothing when it is (#873): said as yours, it names an
    employer the approved sources don't, or something a line under "Unsupported" does. It's shown on a card, never sent, so
    it's held to those two alone: held to what advice is (check_advice), a third of honest reasons went. A clause that says
    what's asked for or what's missing claims nothing."""
    read = set_aside(matchable(text), _as_name(matchable(company), NAME_WORDS["company"]))
    yours = []
    for clause in _REASON_BREAK.split(read):
        found = _REASON_YOURS.search(clause)
        if not found or NEGATIVE.search(clause):
            continue
        said = clause[found.start():]
        said = _REASON_VERB.split(said)[0] if found[0].lower() == "your" else said
        if not _REASON_ASKED.search(f"{clause[:found.start()]} {said}"):
            yours.append(said)
    if not yours:
        return []
    errors = []
    record = re.sub(r"\s+", " ", matchable(sources)).casefold()
    for said in yours:
        for named in _REASON_EMPLOYER.finditer(said):
            name = re.sub(r"['’]s$", "", named[1])
            if any(word.casefold() not in record for word in re.findall(r"\w+", _legal_core(name) or name)):
                errors.append(f"It names {name!r} as somewhere you worked, and your record doesn't.")
    for line in dict.fromkeys(matchable(unsupported_text(cfg, facts)).splitlines()):
        for thing in _things_named(line):
            words = re.compile(r"\W+(?:\w+\W+)?".join(map(_unsupported_pattern, thing)), re.I)
            if thing and any(not _longer_name(said, found, record) for said in yours for found in words.finditer(said)):
                errors.append(f"It says you have what your fact bank lists as unsupported: {line[:120]!r}")
                break
    return list(dict.fromkeys(errors))


# Where a sentence that names two employers may turn from one to the other.
_EMPLOYER_CLAUSE = re.compile(r"[,;:]\s|\s[–—-]\s|\s(?=(?:and|but|then|while|where|before|after)\s)")
# Right before an employer's name, words that say the rest of the sentence was somewhere else: "After Contoso, I led ...".
_NOT_THERE = re.compile(r"\b(?:before|after|until|left|leaving|from|than|unlike|to)\s+(?:[a-z]+\s+){0,2}$", re.I)
# A bullet is another's own when it holds this many of its words, and this much of either is them.
MOVED_WORDS, MOVED_SHARE = 4, 0.6
SMALL_COUNT = 12  # A bare count to here is anyone's, so it takes two words of the record's line beside it to be that line's.


class _Told(NamedTuple):
    """A line of the record or the facts under one employer: which one, the line, its words' roots and its numbers."""
    employer: int
    said: str
    roots: frozenset[str]
    values: frozenset[tuple[str, str]]


class _Employers(NamedTuple):
    """The employers on record, each by name and as a line may name it, what the record says under each, and what any of
    your sources say of each."""
    names: tuple[str, ...]
    named: tuple[re.Pattern[str], ...]
    record: tuple[_Told, ...]
    told: tuple[_Told, ...]

    def at(self, text: str) -> list[tuple[int, re.Match[str]]]:
        """Each employer the text names, and where."""
        return [(i, m) for i, pattern in enumerate(self.named) for m in pattern.finditer(text)]

    def bare(self, text: str) -> str:
        """The text without the employers' names, whose words say nothing of the work."""
        for pattern in self.named:
            text = pattern.sub(" ", text)
        return text


def _measures_in(text: str) -> list[tuple[Quantity, bool]]:
    """Each number of a text that could tell one job from another, and whether it's a small bare count. No year is one."""
    found = [q for q in number_quantities(text) if q.kind in ("percent", "number") and not re.fullmatch(r"(?:19|20)\d\d", q.value)]
    amounts = units.read(text, found) if found else {}
    return [(q, q.kind == "number" and q.start not in amounts and q.value.isdigit() and int(q.value) <= SMALL_COUNT) for q in found]


@functools.lru_cache(maxsize=16)
def _under_employers(record: str, sources: str) -> _Employers:
    """What the record's headings, and the sources' own, put under each employer (#751). Two stints at one are one."""
    names: dict[str, str] = {}
    for row in record.splitlines():
        parts = _role_parts(row.strip()) if row.strip().startswith("### ") else []
        if parts:
            names.setdefault(_legal_core(parts[0]).casefold(), parts[0])
    shown = tuple(names.values())
    known = _Employers(shown, tuple(_employer_named(name, list(shown)) for name in shown), (), ())

    def read(text: str) -> tuple[_Told, ...]:
        told: list[_Told] = []
        under: set[int] = set()
        for row in text.splitlines():
            line = row.strip()
            here = {i for i, _m in known.at(line)}
            if line.startswith("#"):
                under = here if here or len(line) - len(line.lstrip("#")) < 4 else under
                continue
            # A line under one employer that names another may be of either, so it's evidence for both.
            for said in _sentences(without_citations(re.sub(r"^(?:[-*+]|\d+\.)\s+", "", line))) if here | under else ():
                roots = frozenset(_roots(known.bare(said), 4))
                values = frozenset((q.kind, q.value) for q, _small in _measures_in(said))
                told += [_Told(i, said.strip(), roots, values) for i in here | under]
        return tuple(told)
    held = read(record) if len(shown) > 1 else ()
    return known._replace(record=held, told=(*held, *read(sources)) if len(shown) > 1 else ())


def _placed(sentence: str, known: _Employers, under: int | None) -> list[tuple[str, int]]:
    """The sentence's parts, each with the one employer it's said of: the one it names, or else the one it stands under.
    A part that could be of two, or of an employer it only says came before or after, is left out."""
    named = known.at(sentence)
    if not named:
        return [] if under is None else [(sentence, under)]
    there = [(i, m) for i, m in named if not _NOT_THERE.search(sentence, max(0, m.start() - 40), m.start())]
    if len({i for i, _m in named}) == 1:
        # A bullet that only mentions an employer is its own heading's, and not judged.
        return [(sentence, there[0][0])] if there and under in (None, there[0][0]) else []
    parts: list[tuple[str, int]] = []
    ends = [*(cut.start() for cut in _EMPLOYER_CLAUSE.finditer(sentence)), len(sentence)]
    named_in, there_in = ([set[int]() for _end in ends] for _ in range(2))
    for mentions, held in ((named, named_in), (there, there_in)):
        for i, m in mentions:
            held[bisect.bisect_right(ends, m.start())].add(i)
    start, opened = 0, None
    for end, others, here in zip(ends, named_in, there_in, strict=True):
        if len(others) == 1 and here == others:
            parts.append((sentence[start:end], next(iter(here))))
            # "At Contoso, I led ...": what follows an opening that names only the employer is said of it.
            opened = next(iter(here)) if re.fullmatch(r"\W*(?:and |but |then )?(?:at|with|for)\W+", known.bare(sentence[start:end]).lower()) else None
        elif not others and opened is not None:
            parts.append((sentence[start:end], opened))
            opened = None
        else:
            opened = None
        start = end
    return parts


def _said_elsewhere(part: str, at: int, known: _Employers) -> _Told | None:
    """The record's line under another employer that this part of a draft gives to the one at `at`, by a number the record
    gives only there or by the line's own words."""
    roots = frozenset(_roots(known.bare(part), 4))
    own = [told for told in known.told if told.employer == at]
    for q, small in _measures_in(part):
        value = (q.kind, q.value)
        holding = [told for told in known.record if value in told.values]
        if len({told.employer for told in holding}) != 1 or any(value in told.values for told in own):
            continue
        best = max(holding, key=lambda told: len(roots & told.roots))
        if len(roots & best.roots) >= (2 if small else 1):
            return best
    others = [told for told in known.record if told.employer != at]
    best_other = max(others, key=lambda told: len(roots & told.roots), default=None)
    if best_other is None:
        return None
    shared = len(roots & best_other.roots)
    close = shared >= MOVED_WORDS and shared >= MOVED_SHARE * min(len(roots), len(best_other.roots))
    return best_other if close and all(len(roots & told.roots) < shared for told in own) else None


def employer_warnings(rows: Iterable[str], record: str, sources: str, facts: str, label: str,
                      set_aside_text: Callable[[str], str]) -> list[str]:
    """A warning for each sentence that gives one employer what the record, the text of the heading source, gives only to
    another, naming both and quoting the record (#751): a number or a bullet of its own, or a cited fact that names it.
    A bullet is its heading's employer's, and a sentence in prose the one it names. One that names none is let be."""
    known = _under_employers(record, sources)
    if len(known.names) < 2:
        return []
    ids = binding.fact_ids(facts)
    warnings: list[str] = []
    under: int | None = None
    for row in rows:
        line = row.strip()
        if line.startswith(("# ", "## ", "### ")):
            under = next((i for i, _m in known.at(line)), None) if line.startswith("### ") else None
        if line.startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(line):
            for part, at in _placed(set_aside_text(sentence), known, under):
                plain = without_citations(part)
                found = _said_elsewhere(plain, at, known)
                said, whose = (found.said, found.employer) if found else ("", -1)
                for name in CITATION.findall(part) if not found else ():
                    fact = ids.get(name, "")
                    held = {i for i, _m in known.at(fact)}
                    if held and at not in held:
                        said, whose = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", fact), min(held)
                if not said:
                    continue
                quoted = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", without_citations(sentence)).split())[:160]
                warnings.append(f"{label} may credit the wrong employer, {known.names[at]}, in {quoted!r}, but your sources say "
                                f"{said[:LIMIT_QUOTE]!r} under {known.names[whose]}. Move it there, or take it out.")
                break
    return list(dict.fromkeys(warnings))


class _Roles(NamedTuple):
    """The roles on record at one employer, each by its title, and what your sources say under or of each. `lines` gives each
    role its heading, as compared."""
    lines: dict[tuple[str, ...], int]
    held: _Employers


@functools.lru_cache(maxsize=16)
def _under_roles(record: str, sources: str) -> tuple[_Roles, ...]:
    """What the record puts under each role at an employer with more than one (#910)."""
    every: dict[str, list[tuple[tuple[str, ...], str, list[str]]]] = {}
    here: list[tuple[tuple[str, ...], str, list[str]]] | None = None
    open_role = False
    for row in record.splitlines():
        line = row.strip()
        if line.startswith("#### "):
            open_role = here is not None and bool(_role_parts(line))
            if here is not None and open_role:
                here.append((tuple(_role_fields(line)), _role_parts(line)[0], []))
        elif line.startswith("#"):
            parts = _role_parts(line) if line.startswith("### ") else []
            here, open_role = every.setdefault(_legal_core(parts[0]).casefold(), []) if parts else None, False
        elif here and open_role:
            here[-1][2].append(line)
    found: list[_Roles] = []
    for roles in every.values():
        if len(roles) < 2:
            continue
        names = tuple(title for _key, title, _rows in roles)
        named = tuple(_phrase_pattern(name) for name in names)

        def told(at: int, line: str) -> list[_Told]:
            return [_Told(at, said.strip(), frozenset(_roots(said, 4)), frozenset((q.kind, q.value) for q, _small in _measures_in(said)))
                    for said in _sentences(without_citations(_BULLET.sub("", line, count=1)))]
        held = tuple(one for at, (_key, _title, rows) in enumerate(roles) for row in rows for one in told(at, row))
        own: list[_Told] = []
        under: set[int] = set()
        for row in sources.splitlines():
            if row.startswith("#### "):
                under = set()  # The record's own headings, read above.
                continue
            titled = {at for at, pattern in enumerate(named) if pattern.search(row)}
            if row.startswith("#"):
                under = titled
            else:
                own += [one for at in titled | under for one in told(at, row)]
        found.append(_Roles({key: at for at, (key, _title, _rows) in enumerate(roles)}, _Employers(names, (), held, (*held, *own))))
    return tuple(found)


def role_warnings(rows: Iterable[str], record: str, sources: str, label: str, set_aside_text: Callable[[str], str]) -> list[str]:
    """A warning for each bullet a resume puts under one role that the record, the heading source's text, gives only to another at
    the same employer, naming both and quoting the record (#910). It's told by the rule employer_warnings() has."""
    known = _under_roles(record, sources)
    warnings: list[str] = []
    here: tuple[_Roles, int] | None = None
    for row in rows if known else ():
        line = row.strip()
        if line.startswith("#"):
            key = tuple(_role_fields(line)) if line.startswith("#### ") else ()
            here = next(((roles, roles.lines[key]) for roles in known if key in roles.lines), None)
            continue
        if here is None or not _BULLET.match(row):
            continue
        roles, at = here
        for sentence in _sentences(_BULLET.sub("", line, count=1)):
            found = _said_elsewhere(without_citations(set_aside_text(sentence)), at, roles.held)
            if found:
                warnings.append(f"{label} may put a line under the wrong role, {roles.held.names[at]}, in "
                                f"{' '.join(without_citations(sentence).split())[:160]!r}, but your sources say {found.said[:LIMIT_QUOTE]!r} "
                                f"under {roles.held.names[found.employer]}. Move it there, or take it out.")
    return list(dict.fromkeys(warnings))


# What only your master resume or letter says, a language your fact for the work doesn't name, and a bullet no source says
# anything like. Each word of them is on record somewhere, so the terms check passes them, and they're only ever warned about.
# With fewer lines than this a fact bank has hardly been started, so it says nothing by what it leaves out.
FEW_FACTS = 5
# How much of a bullet the line of the sources nearest to it holds, and how much of it no line does, for it to be like none.
NEAR_SHARE, STRANGE_SHARE = 0.4, 0.1
# The sections of a master resume that are themselves the record of what they list, as its headings are of your roles.
_RECORD_SECTION = re.compile(r"##\s+.*\b(?:education|training|certif\w*|licen[cs]\w*|credentials?|registrations?|accreditations?|patents?|"
                             r"publications?|awards?|honou?rs|memberships?)\b", re.I)
_WORK_SECTION = re.compile(r"##\s+.*\b(?:experience|projects?|employment|work|career|open[ -]source)\b", re.I)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
# Languages by name, and those whose name is a word or a letter only after "in". A closed list: any other name that a line
# adds to a fact is as often the employer, a place or the same tool said in full.
_LANGUAGE_NAMES = ("Python", "C++", "C#", "Java", "JavaScript", "TypeScript", "Rust", "Golang", "MATLAB", "Simulink", "Ruby", "Perl", "PHP", "Kotlin",
                   "Scala", "Fortran", "COBOL", "Verilog", "SystemVerilog", "VHDL", "Haskell", "Erlang", "Elixir", "Lua", "SQL", "Bash", "PowerShell",
                   "VBA", "LabVIEW", "Objective-C")
_LANGUAGE_WORDS = ("C", "Go", "R", "Swift")
_LANGUAGE = re.compile(rf"(?<![\w+#.-])(?:(?P<name>{'|'.join(map(re.escape, _LANGUAGE_NAMES))})|(?<=\bin )(?P<word>{'|'.join(_LANGUAGE_WORDS)}))(?![\w+#&])")
# The same languages in a fact, which is typed by hand: in any capitals, with a version after, the words and letters anywhere,
# and by the other names they go by. Reading too much in a fact only costs a warning; too little gives a false one.
_TYPED_AS = {**{name.lower(): name for name in (*_LANGUAGE_NAMES, *_LANGUAGE_WORDS)}, "golang": "Go", "cpp": "C++", "c sharp": "C#", "csharp": "C#",
             "js": "JavaScript", "java script": "JavaScript", "ts": "TypeScript", "type script": "TypeScript", "objective c": "Objective-C",
             "lab view": "LabVIEW", "power shell": "PowerShell", "system verilog": "SystemVerilog"}
_TYPED_LANGUAGE = re.compile(rf"(?<![\w°])({'|'.join(map(re.escape, sorted(_TYPED_AS, key=len, reverse=True)))})(?:\d[\w.]*)?(?![\w+#&])", re.I)
# Where another thing done or said opens in a sentence, as "with hands-on work in C++" does after a comma.
_ANOTHER_THING = re.compile(rf"[,;:()]|\s(?:with|while)\s|\sand\s+(?=(?:\w+ed|{'|'.join(PAST)})\b)", re.I)
# Verbs that say something was made, whatever it was.
_MADE_ROOTS = frozenset(map(_root, ("build", "write", "create", "develop", "make", "design", "implement", "add", "use", "work", "code",
                                    "program", "maintain")))


def _master_names(terms: list[str], cfg: dict[str, Any], besides: str) -> list[str]:
    """Those of `terms` the master resume and letter write only as a name, as "Renode" is. "Machines" at the start
    of a skills line is an ordinary word, and so is one the other sources have in another form."""
    if not terms:
        return []
    masters = "\n".join(_sources_text(source_body(rel, _source_text(rel))) for rel in _master_documents(cfg))
    names, held = named_terms(masters), _roots(besides)
    return [term for term in terms if len(term) > 1 and term.lower() in names and _root(_stem(term)) not in held]


def _master_documents(cfg: dict[str, Any]) -> list[str]:
    """The approved sources that are your master resume and letter: the heading source, and any by a draft's own name."""
    return [rel for rel in dict.fromkeys(cfg["guard"]["approved_sources"])
            if rel == cfg["guard"]["heading_source"] or rel.rpartition("/")[2] in DRAFT_LABELS]


def _besides_master(sources: str, cfg: dict[str, Any]) -> str:
    """The sources, as check_text reads them, less what only your master resume and letter say of your work. Their name,
    headings and the sections that are a record in themselves stay, since a draft is held to those."""
    masters = _master_documents(cfg)
    if not masters:
        return sources
    left = Counter(sources.splitlines())
    record: list[str] = []
    for rel in masters:
        kept = False
        for row in _sources_text(source_body(rel, _source_text(rel))).splitlines():
            left[row] -= 1
            if row.startswith("## "):
                kept = bool(_RECORD_SECTION.match(row))
            if kept or row.lstrip().startswith(("#", "= ", "@ ")):
                record.append(row)
    said: list[str] = []
    for row in sources.splitlines():
        if left[row] > 0:
            left[row] -= 1
            said.append(row)
    return "\n".join([*said, *record])


@functools.lru_cache(maxsize=16)
def _evidence_besides(besides: str) -> NumberEvidence:
    """The numbers of _besides_master()'s text, read as check_text reads the sources'."""
    return number_evidence(without_contact(FISCAL_YEAR.sub(_fiscal, besides)))


def _given_by_facts(value: Quantity, known: tuple[tuple[Quantity, ...], ...]) -> bool:
    """Whether a percentage or a multiple is only a fact's own numbers worked out or written another way: "0.15" as 15%, or
    "from 42 s to 9 s" as 79% less, to the digits it's written to. That's a sum to check, and no claim of its own."""
    if value.amount is None or value.kind not in ("percent", "multiple"):
        return False
    given, near = float(value.amount), 0.5 * 10 ** value.exponent + 1e-9
    scale = 100 if value.kind == "percent" else 1
    for held in known:
        amounts = [float(q.amount) for q in held if q.amount is not None and q.kind in ("number", "percent")]
        if any(abs(amount * scale - given) <= near for amount in amounts if scale == 100 and amount < 1 or scale == 1):
            return True
        for one, other in itertools.combinations(amounts[:40], 2):
            low, high = sorted((abs(one), abs(other)))
            if low and any(abs(made * scale - given) <= near for made in ((high - low) / high, (high - low) / low, high / low, low / high)):
                return True
    return False


@functools.lru_cache(maxsize=16)
def _fact_numbers(facts: str) -> tuple[tuple[Quantity, ...], ...]:
    return tuple(found for row in facts.splitlines() if (found := tuple(number_quantities(row))))


def _master_figures(body: str, starts: set[int], besides: str) -> list[str]:
    """The figures of a draft that start at `starts`, those only the master gives, as a warning names them: "47%", "40
    engineers". A year, a multiple in words and a bare count to SMALL_COUNT say too little to ask about."""
    figures: list[str] = []
    for q in number_quantities(body) if starts else ():
        small = q.plain() and (q.amount is None or q.amount <= SMALL_COUNT or bool(re.fullmatch(r"(?:19|20)\d\d", q.value)))
        if q.start not in starts or small or not re.search(r"\d", q.text) or _given_by_facts(q, _fact_numbers(besides)):
            continue
        said = q.text.strip().rstrip(",")
        noun = _count_noun(body[q.end:q.end + 80], 0) if q.kind == "number" else ""
        figures.append(f"{said} {noun}" if noun else said)
    return figures


@functools.lru_cache(maxsize=8192)
def _said_roots(text: str) -> frozenset[str]:
    """What a line says, for telling whether two are about the same work: the roots of its words, a compound's parts apart,
    its short forms in capitals and its numbers."""
    short = {word.rstrip("s").lower() for word in re.findall(r"\b[A-Z][A-Z0-9]+s?\b", text)}
    return frozenset(_roots(text.replace("-", " "), 4) | short | {q.value for q in number_quantities(text)})


def _languages(text: str) -> dict[str, tuple[int, int]]:
    """Each language a text names, and where it first does. "C/C++" names C++."""
    found: dict[str, tuple[int, int]] = {}
    for m in _LANGUAGE.finditer(text.replace("C/C++", "    C++")):
        found.setdefault(m[0], m.span())
    return found


def _typed_languages(text: str) -> frozenset[str]:
    """The languages a line of the facts names, by the names _languages() gives a draft's. "C/C++" is both here."""
    found = {_TYPED_AS[m[1].lower()] for m in _TYPED_LANGUAGE.finditer(text)}
    return frozenset(found | {"Golang"} if "Go" in found else found)


class _Fact(NamedTuple):
    """A line of the facts: as it's quoted, what it says, the languages it names, and the section it's in."""
    said: str
    roots: frozenset[str]
    languages: frozenset[str]
    section: str


@functools.lru_cache(maxsize=16)
def _fact_rows(facts: str) -> tuple[_Fact, ...]:
    found: list[_Fact] = []
    section = ""
    for row in facts.splitlines():
        if row.lstrip().startswith(("#", "= ", "@ ")):
            section = row.lstrip("# ") if row.startswith("#") else section
        elif row.strip():
            said = _BULLET.sub("", row, count=1).strip()
            found.append(_Fact(said, _said_roots(_TYPED_LANGUAGE.sub(" ", said)) - _MADE_ROOTS, _typed_languages(said), section))
    return tuple(found)


@functools.lru_cache(maxsize=16)
def _roots_on_record(known: tuple[_Fact, ...]) -> frozenset[str]:
    return frozenset().union(*(_said_roots(one.said) for one in known))


def _names_section(said: frozenset[str], fact: _Fact) -> bool:
    """Whether a sentence says whose work it is by its section's title, as "Lodestar, a Python tool" does of a fact under
    "## Lodestar (personal project)": by the title's first word, or one the fact itself doesn't use."""
    return bool(said & (_said_roots(fact.section) - fact.roots) or said & _said_roots(fact.section.partition(" ")[0]))


def master_only_warnings(terms: list[str], numbers: list[str], label: str) -> list[str]:
    """A warning for what a draft uses that only the master resume or letter gives. It's asked of the claim, not of the
    draft, so a line in the fact bank, or a term approved, settles it for every draft that uses it."""
    used = [*dict.fromkeys(terms), *dict.fromkeys(numbers)]
    if not used:
        return []
    listed = " and ".join(part for part in (", ".join(used[:15][:-1]), used[:15][-1]) if part)
    return [f"{label} uses {listed}, which only your master resume or letter gives. If that's true, add it to your fact bank; "
            "if not, take it out of both."]


def language_warnings(rows: Iterable[str], facts: str, label: str, disclaimers: list[str], flagged: list[str]) -> list[str]:
    """A warning for each sentence that plainly retells one fact and adds a language that neither it nor any other fact the
    sentence draws on names, quoting the fact: "a C++ simulation" where the facts have it in Python. A language in `flagged`,
    the terms already named as not on record, isn't named again."""
    known = _fact_rows(facts)
    if len(known) < FEW_FACTS:
        return []
    warnings: list[str] = []
    listing = False
    for row in rows:
        line = row.strip()
        if line.startswith("## "):
            listing = bool(_SKILLS_HEADING.match(line))
        if listing or line.startswith(("#", "= ", "@ ")) or _SKILLS_LABEL.match(line):
            continue
        for sentence in _sentences(_BULLET.sub("", line, count=1)):
            named = _languages(sentence)
            if not named:
                continue
            said = _said_roots(_LANGUAGE.sub(" ", sentence)) - _MADE_ROOTS
            fact = max(known, key=lambda one: len(said & one.roots))
            shared = len(said & fact.roots)
            if shared < MOVED_WORDS or shared < MOVED_SHARE * min(len(said), len(fact.roots)):
                continue
            cuts = [0, *(m.start() for m in _ANOTHER_THING.finditer(sentence)), len(sentence)]
            added: list[str] = []
            for language, (start, end) in named.items():
                at = bisect.bisect_right(cuts, start)
                clause = _said_roots(_LANGUAGE.sub(" ", sentence[cuts[at - 1]:cuts[at]])) - _MADE_ROOTS
                # Its own part of the sentence has to be about the fact's work too, or add nothing to it, as "in C++" does.
                if language in flagged or language in fact.languages or 2 * len(clause & fact.roots) < len(clause):
                    continue
                if _disclaimed(sentence[:start], sentence[end:], disclaimers) or _DENIES.search(sentence):
                    continue
                if not any(language in other.languages and (
                        len(said & other.roots) >= 3 or clause & other.roots - fact.roots
                        or other.roots and 2 * len(said & other.roots) >= len(other.roots)
                        or other.section == fact.section and _names_section(said, fact)) for other in known) and (
                        language not in _typed_languages(fact.section)):
                    added.append(language)
            if added:
                warnings.append(f"{label} says {' and '.join(added)} in {' '.join(sentence.split())[:160]!r}, but your fact for that work doesn't: "
                                f"{fact.said[:LIMIT_QUOTE]!r}. If the line is true, add it to your fact bank; if not, change the line.")
    return list(dict.fromkeys(warnings))


# A name as a tool's is written: a capital first, and so "KiCad", "MQTT" and "STM32". A compound such as "Grafana-based" isn't one.
_PROPER = re.compile(r"(?<![\w+#.-])[A-Z](?:[\w+#./]*[\w+#])?(?![\w+#-])")
_NAME_OPENS = re.compile(r"(?:^|[.!?:;]\s)\W*$")  # Where any word has a capital.


@functools.lru_cache(maxsize=1024)
def _names_in_place(text: str) -> dict[str, tuple[str, str]]:
    """Each name in a text, other than a language, with the words right before and after it. One that opens a sentence counts
    only when it has another capital or a figure in it."""
    found: dict[str, tuple[str, str]] = {}
    for m in _PROPER.finditer(text):
        if _LANGUAGE.fullmatch(m[0]) or _NAME_OPENS.search(text[max(0, m.start() - 4):m.start()]) and not re.search(r"[A-Z0-9]", m[0][1:]):
            continue
        before, after = re.search(r"([\w'’-]+)\s+$", text[max(0, m.start() - 40):m.start()]), re.match(r"\s+([\w'’-]+)", text[m.end():m.end() + 40])
        found.setdefault(m[0], (before[1].lower() if before else "", after[1].lower() if after else ""))
    return found


def _same_name(one: str, other: str) -> bool:
    """Whether two names may be one, said in short and in full: "STM" and "STM32", or "FEA" and the "Element" of its "Finite Element"."""
    one, other = sorted((one, other), key=len)
    return one.lower() in other.lower() or one.isupper() and other[0] in one


def swapped_warnings(rows: Iterable[str], facts: str, sources: str, label: str, disclaimers: list[str], ordinary: frozenset[str]) -> list[str]:
    """A warning for each sentence of a resume that plainly retells one fact and has another tool where the fact names one: "in Altium" where
    the fact has "in KiCad" (#944). The two have the same word before them or after, the fact's own is gone, and no line of
    `sources` about that work names the draft's. `ordinary` is names that are no tool of yours, as the employer's is."""
    known = _fact_rows(facts)
    if len(known) < FEW_FACTS:
        return []
    warnings: list[str] = []
    listing = False
    for row in rows:
        line = row.strip()
        if line.startswith("## "):
            listing = bool(_SKILLS_HEADING.match(line))
        if listing or line.startswith(("#", "= ", "@ ")) or _SKILLS_LABEL.match(line):
            continue
        for sentence in _sentences(_BULLET.sub("", line, count=1)):
            named = {name: place for name, place in _names_in_place(sentence).items() if name.lower() not in ordinary}
            if not named:
                continue
            said = _said_roots(_LANGUAGE.sub(" ", sentence)) - _MADE_ROOTS
            fact = max(known, key=lambda one: len(said & one.roots))
            shared = len(said & fact.roots)
            if shared < MOVED_WORDS or shared < MOVED_SHARE * min(len(said), len(fact.roots)):
                continue
            low = sentence.lower()
            gone = {name: place for name, place in _names_in_place(fact.said).items() if name.lower() not in low}
            for name, (before, after) in named.items():
                instead = next((other for other, (first, last) in gone.items() if before and before == first or after and after == last), "")
                if not instead or any(_same_name(name, other) for other in gone) or _DENIES.search(sentence):
                    continue
                at = low.index(name.lower())
                if _disclaimed(sentence[:at], sentence[at + len(name):], disclaimers) or any(
                        name.lower() in other.said.lower() and (len(said & other.roots) >= 3 or 2 * len(said & other.roots) >= len(other.roots))
                        for other in _fact_rows(sources)):
                    continue
                warnings.append(f"{label} says {name} in {' '.join(sentence.split())[:160]!r}, where your fact for that work says {instead}: "
                                f"{fact.said[:LIMIT_QUOTE]!r}. If the line is true, add it to your fact bank; if not, change the line.")
    return list(dict.fromkeys(warnings))


def unlike_warnings(rows: Iterable[str], sources: str, label: str, patterns: list[str]) -> list[str]:
    """A warning for each bullet of a resume's work that no line of the sources says anything like: it shares fewer than three
    words, names or numbers with every one, and less than half its own. "Rewrote the slowest parts of the motion planner in
    C++" passes the terms check wherever C++ is on record. Of one with more words the nearest line holds under NEAR_SHARE, and
    more than STRANGE_SHARE are in no line at all (#944). One that holds what `patterns` match, a name, a figure or a claim
    blocked already, isn't judged twice."""
    known = _fact_rows(sources)
    if len(known) < FEW_FACTS:
        return []
    warnings: list[str] = []
    work = False
    for row in rows:
        line = row.strip()
        if line.startswith("## "):
            work = bool(_WORK_SECTION.match(line))
        bullet = _BULLET.match(line)
        if not work or not bullet or any(mentions(pattern, line) for pattern in patterns):
            continue
        said = _said_roots(line[bullet.end():])
        if len(said) < 4:
            continue
        nearest = max(len(said & _said_roots(one.said)) for one in known)
        if nearest < min(3, len(said) / 2) or nearest < NEAR_SHARE * len(said) and len(said - _roots_on_record(known)) > STRANGE_SHARE * len(said):
            warnings.append(f"{label} says {' '.join(line[bullet.end():].split())[:160]!r}, and no line of your sources says anything like it. "
                            "If the line is true, add it to your fact bank; if not, take it out.")
    return list(dict.fromkeys(warnings))


def check_resume_structure(text: str, cfg: dict[str, Any], reference: str | None = None,
                           confirmed: frozenset[str] | None = None, claims_out: list[str] | None = None,
                           facts: str | None = None) -> tuple[list[str], list[str]]:
    """The draft's employers, titles and dates against the heading source. `reference` is that source's text when the
    caller has read it already, as check_application does so that what it hashes is what was compared. A line you
    confirmed as honest isn't held to it, as in check_text, and claims_out gains each role finding. `facts` is the fact
    bank's text, by default read from the workspace, which only says where a licence it lists has to be (#475)."""
    errors: list[str] = []
    warnings: list[str] = []
    source = ROOT / cfg["guard"]["heading_source"]
    if reference is None and source.exists():
        reference = confirmations.without(source.read_text(encoding="utf-8"))
    if reference is None:
        # Nothing to compare the employers, titles and dates with, so nothing can pass that check.
        return [f"heading_source under [guard] in profile/search.toml is {cfg['guard']['heading_source']!r}, which isn't in "
                "your workspace. Point it at your own master resume."], warnings
    roles_found = role_errors(_unconfirmed(text, confirmed_lines(cfg) if confirmed is None else confirmed), reference,
                              warnings=warnings, facts=fact_bank(cfg) if facts is None else facts)
    errors += roles_found
    if claims_out is not None:
        claims_out += roles_found
    for heading in sorted(_role_headings(reference) - _role_headings(text)):
        warnings.append(f"Left out of the timeline: {heading.lstrip('# ')}")
    for needed in ("## Experience", "## Education"):
        if not any(row.strip().startswith(needed) for row in text.splitlines()):
            errors.append(f"Resume is missing the {needed[3:]} section.")
    for item in cfg["guard"].get("expected_on_resume", []):
        if item["text"] not in text:
            warnings.append(f"{item['label']} isn't on this resume.")
    return errors, warnings


def _role_headings(doc: str) -> set[str]:
    """A document's employer and role headings, stripped first, as the builder does: an indented heading still prints
    as a heading."""
    return {row.strip() for row in doc.splitlines() if row.strip().startswith(("### ", "#### "))}


# A title right before "experience" or the like, after "my", "years of" or opening a line: "My VP of Engineering
# experience", "6 years of Principal ... experience", "- Engineering director experience on 3 robot launches" (#400),
# "10 years matron experience", "six years' matron experience" (#421). The title check reads "experience" there as
# making the title a thing's name, as in "developer tools".
EXPERIENCE_TITLE = re.compile(r"(?:^(?:[-+*•]\s+)?|\b(?i:my|our|(?:years?|months?|decades?)['’]?(?:\s+of)?)\s+)"
                              r"((?:[^\W\d_][\w.'’+&-]*\s+){1,8}?)(?i:-\s*)?(?i:experience|background|expertise|tenure)\b",
                              re.M)


def experience_title_errors(body: str, sources: str, label: str, rows_out: dict[str, set[int]] | None = None) -> list[str]:
    """Each title a draft gives as experience you have, right before "experience", that the record doesn't hold. The
    job's own title is no exception: "My Principal ... experience" claims it (#400). rows_out is as in title_errors."""
    errors: list[str] = []
    known: Set[tuple[str, ...]] | None = None
    for at, row in enumerate(body.splitlines()):
        row = row.strip()
        if row.startswith(("#", "= ", "@")):
            continue
        text = _title_line(row)
        for found in EXPERIENCE_TITLE.finditer(text):
            words = found.group(1)
            # Every title that ends right before "experience", whoever the words before it would make it: "my" makes
            # it yours here, as "My VP of Engineering experience" does.
            read = _Words(words)
            spans = [(phrase, key) for phrase, key, _start, end, _several in _spans(read)
                     if end == len(read.text.rstrip()) and not phrase.endswith(("'s", "’s", "s'", "s’"))]
            # A job alone in lowercase, right after "my", "our" or "years of": "My matron experience", "years of matron
            # experience", "six years' matron experience". "Developer experience" is a field's name (#421).
            last = words.split()[-1]
            # The two words before it, read from a few characters back, so a long line costs no more per match (#432).
            said = [_bare(word) for word in (text[max(found.start(1) - 80, 0):found.start(1)] + words).split()[-3:-1]]
            claimed = said[-1:] in (["my"], ["our"], ["years"], ["months"], ["decades"]) or (
                said[-1:] == ["of"] and len(said) > 1 and bool(re.fullmatch(r"years?|months?|decades?", said[-2])))
            if (not spans and claimed and last.isalpha() and last.islower()
                    and (_role_word(last) or _agent_noun(_title_word(last)))
                    and _title_word(last) not in GENERIC_ROLES | {"developer"}):
                spans = [(last, _title_key([last]))]
            for phrase, key in spans:
                known = known_titles(sources) if known is None else known
                message = (f"{label} gives a title your record doesn't hold as experience you have: {phrase!r}. "
                           "\"My ... experience\" and \"years of ... experience\" claim the title. Name a title your "
                           "record holds, or say what you did.")
                if _held(key, known):
                    continue
                if message not in errors:
                    errors.append(message)
                if rows_out is not None:
                    rows_out.setdefault(message, set()).add(at)
    return errors


def role_errors(text: str, reference: str, company: str = "", target: str = "", sources: str = "",
                warnings: list[str] | None = None, facts: str = "") -> list[str]:
    """The employers, titles and dates a resume or letter prints that the heading source doesn't hold as written. The
    builder prints a letter's role headings as it prints a resume's, so both are held to the record (#282). `company`
    and `target` are the employer and title applied for: a letter may name that title at that company, as what it's
    applying for, but at no employer on record, and gives no other title at an employer the record doesn't have (#324).
    A title the line doesn't plainly claim, or an employer it doesn't name in the title's clause, gives
    a warning in `warnings` instead, for the writer to check (s2-warn). `facts`, the fact bank's text, vouches for
    nothing here: a licence it lists that the record doesn't is blocked as before, saying to add it there (#475)."""
    errors: list[str] = []
    notes: list[str] = []
    text, reference = printed(text), printed(reference)
    approved = _role_headings(reference)
    for heading in sorted(_role_headings(text) - approved):
        errors.append(f"Employer, title or dates differ from your record: {heading!r}")
    # The builder prints each role with the employer above it, so a role moved under another employer is a false claim
    # even though both headings are on record.
    record = _employers(reference)
    for role, employer in _employers(text).items():
        if role in approved and role in record and employer != record[role]:
            errors.append(f"{role.lstrip('# ')!r} sits under {(employer or 'no employer').lstrip('# ')!r}, but your record "
                          f"has it under {(record[role] or 'no employer').lstrip('# ')!r}.")
    # A line shaped like a role heading, written as plain or bold text, reads as one on the page. Each of its parts has
    # to belong to one role on record: its title, place and dates, and its employer's name. Under a heading over
    # licences, it may instead belong to a line the record lists under one, as a licence held (#459).
    held = _held_roles(reference)
    roles = _record_roles(reference)
    every = {key for keys in roles.values() for key in keys}
    dates = _record_dates(reference)
    employed = _employer_dates(reference)
    licences = _licences(reference)
    own_rows = {row.strip() for row in reference.splitlines()}
    banked = _licences(facts, labelled=True) if facts else []
    # The candidate's name, so a title said of it is theirs: "Alex Rivera, who was VP of Engineering at ..." (adv-who).
    own = _no_one_else(text, reference)
    listed = False
    for row in text.splitlines():
        line = row.strip()
        if line.startswith(("# ", "## ")):
            listed = bool(LICENCE_HEADING.match(line))
        fields = _role_line(line, set(roles))
        if fields is not None:
            licensed = any(_comparable(fields) <= licence for licence in licences)
            if not any(_comparable(fields) <= role for role in held) and not (listed and licensed):
                errors.append(f"Employer, title or dates differ from your record: {line!r}" + (
                    ". Your master resume lists it as a licence, so put it under a heading for them, such as "
                    "## Certifications, where it doesn't read as a role." if licensed
                    else FACT_BANK_LICENCE + ("it passes here." if listed else "put it under one here too.")
                    if any(_comparable(fields) <= licence for licence in banked)
                    else _dates_wrong(line, roles, dates, employed) or (NO_ROLE_OF_YOURS if line in own_rows else "")))
            continue
        # In a sentence too, a title named with an employer has to be one held there: "As Principal Firmware Engineer
        # at Lakeshore Instruments, I built ..." is a role the record doesn't hold, though each half is on it (#312).
        if line.startswith(("@", "### ", "#### ")):
            continue
        quoted = line[:160]
        read, aim = _one_piece(line, target, every)
        # Cut even where the record holds the first part, for the checks that ask where a title was held: "..., which I
        # held at Lakeshore Instruments" is held to where the record has it, either way it's read. And where the line
        # names the job whole only as the role applied for, "the Embedded Software Engineer (Motor Control) role" names
        # no employer "Motor Control" (#530).
        cut, first = _one_piece(line, target, set())
        whole_applied = cut != read and _applying_whole(line, target)
        paired = _mispaired(read, roles, aim, own)
        if paired:
            (errors if paired[2] else notes).append(
                f"{_DIFFER if paired[2] else _MAY_DIFFER}: {quoted!r} names {paired[0]!r} at {paired[1]!r}, which your "
                f"record doesn't hold.{'' if paired[2] else _CHECK_PAIRING}")
            continue
        elsewhere = (None if whole_applied else _held_elsewhere(read, roles, company, aim, sources or reference, own)) \
            or _held_elsewhere(cut, roles, company, first, sources or reference, own)
        if elsewhere:
            (errors if elsewhere[3] else notes).append(
                f"{_DIFFER if elsewhere[3] else _MAY_DIFFER}: {quoted!r} names {elsewhere[0]!r} at {elsewhere[1]!r}, "
                f"which isn't an employer on your record{elsewhere[2]}."
                + (_starts_the_same(elsewhere[1], reference) if elsewhere[3] else "")
                + (" Name a title only where your record holds it, and the job's own only as the role you're applying "
                   "for." if elsewhere[3] else _CHECK_PAIRING))
            continue
        held_at = (_job_title_held_at(read, roles, aim, company, sources or reference)
                   or _job_title_held_at(cut, roles, first, company, sources or reference))
        if held_at:
            phrase, name, what = held_at
            errors.append(f"{_DIFFER}: {quoted!r} names {phrase!r} at {name!r}, "
                          + ("which your record doesn't hold." if what == "record" else
                             f"which isn't an employer on your record{', but the company you are applying to' if what == 'applied' else ''}."
                             f"{_starts_the_same(name, reference)} Name a title only where your record holds it, and the job's own "
                             "only as the role you're applying for."))
            continue
        aimed = _job_title_held(read, roles, aim, own)
        if aimed and aimed[1]:
            errors.append(f"{_DIFFER}: {quoted!r} reads as holding {aimed[0]!r}, the job's own title, which your record "
                          f"doesn't hold. Name it only as the role you're applying for, as in \"applying for the {aimed[0]} "
                          "role\".")
            continue
        if aimed:
            # Said as the title warnings say it: what's unsure, and what to do in each case (#473).
            notes.append(f"{_MAY_DIFFER}: {quoted!r} names {aimed[0]!r}, the job's own title, which your record doesn't "
                         + (f"hold, and may not deny it. {_PLAIN_DENIAL}{_plain_denial(aimed[0])}." if aimed[2] else
                            "hold, without saying whose it is. If it's someone else's, it can stay as it is. If you held "
                            "it, it can stay too. If it reads as yours and you didn't hold it, say whose it is, as in "
                            f"reported to the {aimed[0]}, or name it only as the role you're applying for, as in "
                            f"\"applying for the {aimed[0]} role\"."))
            continue
        # And the dates it gives that role, however they're written: "since 2017", "2017 onward", "from 2017 to 2026"
        # (#337), or its employer with no title: "I worked at Larkmoor from 2008" (s2-warn).
        for sentence in _sentences(line):
            wrong = _dates_wrong(sentence, roles, dates, employed)
            if wrong:
                # Dates beside a title you held, or one the line claims, are yours; beside only titles it doesn't
                # say whose they are, they may be someone else's.
                spans = _title_spans(_title_line(sentence), own)
                on_record = {key for keys in roles.values() for key in keys}
                sure = not spans or any(span[4] or _held(span[1], on_record) for span in spans)
                (errors if sure else notes).append(f"{_DIFFER if sure else _MAY_DIFFER}: {sentence.strip()[:160]!r}{wrong}"
                                                   + ("" if sure else _CHECK_PAIRING))
    if warnings is not None:
        warnings += [note for note in dict.fromkeys(notes) if note not in warnings]
    return errors


# What a block for a line shaped like a role adds where the master resume has that very line, but heads no role with it.
ADD_THE_JOB = " If it was a job, add it under Work history. If it wasn't, such as volunteer work, write"
NO_ROLE_OF_YOURS = (". Your master resume has this line, set out as a role, but heads no role with it."
                    f'{ADD_THE_JOB} it as a sentence, as in "Volunteer usher at the Riverside Theatre in 2021".')
# What the role check says of a title held at an employer or dates the record doesn't have, and of one the line may not
# say is the candidate's, or held there (s2-warn).
_DIFFER = "Employer, title or dates differ from your record"
_MAY_DIFFER = "Employer, title or dates may differ from your record"
_CHECK_PAIRING = (" The line doesn't say plainly that you held it there. If it's someone else's, or held somewhere "
                  "else, it can stay. If it says you held it there, change it to match your record.")


def _role_text(line: str) -> str:
    """A line as its role parts are read: markup out, any dash or bar read as the usual one, a date range written with
    "to" read as one with a dash, a month as its first three letters, and a full stop after the last date dropped."""
    line = re.sub(r"^(?:#{1,6}|[-+~=])\s+", "", line.replace("*", "").strip().translate(ROLE_CHARACTERS))
    line = RANGE_WORD.sub("–", RANGE_DASH.sub("–", line))
    line = MONTH_WORD.sub(lambda m: m.group(1)[:3], line)
    return re.sub(r"(?:(?<=\d)|(?<=present)|(?<=current)|(?<=today)|(?<=now))\.$", "", line, flags=re.I)


def _role_parts(line: str) -> list[str]:
    """The parts of a line shaped like a role heading, as written."""
    return [" ".join(part.split()) for part in ROLE_FIELD_BREAK.split(_role_text(line)) if part.strip()]


def _role_fields(line: str) -> list[str]:
    """The parts of a line shaped like a role heading, each as compared: "**Title**, Employer, Aug 2012 – Jun 2017" is
    title, employer and one date range."""
    return [part.lower() for part in _role_parts(line)]


def _title_field(part: str) -> bool:
    """Whether a part of a line is a title and nothing else: "Principal Firmware Engineer" or "Director"."""
    words = _title_line(part).split()
    if len(words) == 1:
        return _title_word(words[0]) in ROLE_NOUNS
    return any(len(phrase.split()) == len(words) for phrase, _key, _before, _start, _sure in _title_spans(part))


def _name_like(part: str) -> bool:
    """Whether a part of a line reads as a name, such as a place or an employer, rather than as words of a sentence."""
    words = part.split()
    return 0 < len(words) <= 6 and all(word[:1].isupper() or word[:1].isdigit() or word.lower() in NAME_JOINERS
                                       for word in words)


def _role_line(line: str, employers: set[str] | None = None) -> set[str] | None:
    """The parts of a line that isn't a heading but is shaped like a role heading, or None. A line with two pipes and a
    year is one, as before, and so is one that opens with a title, as "Director" or "Principal Firmware Engineer", and
    gives a date or a date range after it. So is a line naming a title with a date or one of `employers`, in any order,
    whose other parts read as names, so a sentence with commas and a year isn't one (#312)."""
    if not line or line.startswith(("#", "@")):
        return None
    parts = _role_parts(line)
    fields = [part.lower() for part in parts]
    if ROLE_LINE.match(line.replace("*", "").translate(ROLE_CHARACTERS)):
        return set(fields)
    if len(parts) < 2:
        return None
    titled = {i for i, part in enumerate(parts) if _title_field(part)}
    if not titled:
        return None
    dated = {i for i, field in enumerate(fields) if DATE_FIELD.fullmatch(field)}
    if 0 in titled and any(i > 0 for i in dated):
        return set(fields)
    named = {i for i, field in enumerate(fields) if field in (employers or set())}
    if (dated or named) and all(i in titled | dated | named or _name_like(part) for i, part in enumerate(parts)):
        return set(fields)
    return None


def _record_roles(reference: str) -> dict[str, list[tuple[str, ...]]]:
    """Each employer on record, as its heading names it in lowercase, with the titles of the roles under it."""
    roles: dict[str, list[tuple[str, ...]]] = {}
    employer: str | None = None
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith("## "):
            employer = None
        elif line.startswith("### "):
            fields = _role_fields(line)
            employer = fields[0] if fields else None
            if employer:
                roles.setdefault(employer, [])
        elif line.startswith("#### ") and employer:
            roles[employer].append(_title_key(_title_line(line.removeprefix("#### ")).split("|")[0].split()))
    return roles


def _starts_the_same(name: str, reference: str) -> str:
    """What a block for an employer not on record adds when one on record starts with the same words, as the record writes
    it, so a name cut short or run on is told from one that isn't there (#860)."""
    said = [word.casefold() for word in _legal_core(name).split()]
    for row in reference.splitlines():
        held = (_role_parts(row.strip()) or [""])[0] if row.strip().startswith("### ") else ""
        words = [word.casefold() for word in _legal_core(held).split()]
        if said and words and words[:len(said)] == said[:len(words)]:
            return f" Your record has {held!r}."
    return ""


def _employer_named(employer: str, others: list[str]) -> re.Pattern[str]:
    """An employer's name in a line: whole in any case, its first word alone, capitalized, when that word is long
    enough to be a name and no other employer on record starts with it, or without its legal suffix (_legal_name). When
    that word is all the name has but its suffix, a longer name it starts is another's: "Ternbase Robotics" isn't
    "Ternbase Corporation" (#899)."""
    return _employer_pattern(employer, tuple(others))


@functools.lru_cache(maxsize=256)
def _employer_pattern(employer: str, others: tuple[str, ...], legal: bool = True) -> re.Pattern[str]:
    """_employer_named's pattern, or without the short legal name when `legal` is False, for a name already cut from
    its line, whose short legal name is looked for in the line itself (_employer_at)."""
    words = employer.split()
    whole = r"\s+".join(re.escape(word) for word in words)
    first = words[0] if len(words) > 1 else ""
    short = (len(first) >= 4 and first not in ORDINARY_CAPS and _title_word(first) not in ROLE_NOUNS
             and not any(other.split()[0] == first for other in others if other != employer))
    alone = rf"|{re.escape(first[0].upper())}(?i:{re.escape(first[1:])})" if short else ""
    if alone and _legal_core(employer) == first:
        alone += _NO_LONGER_NAME
    return re.compile(rf"(?<!\w)(?:(?i:{whole}){alone}{_legal_name(employer, others) if legal else ''})(?!\w)")


def _employer_at(employer: str, others: list[str], name: str, text: str, at: int, whole: bool = False) -> bool:
    """Whether `name`, cut from `text` at `at`, names this employer: in full or by its first word, as a name on its own
    is, or by its short legal name read in the line itself, where what follows the name is seen, since a name cut
    before "and Partners" or "(UK)" would otherwise read as the employer on record (#508). With `whole`, the name must
    be all of it, as a fullmatch. An `at` below 0 says the name is whole, not cut from `text`."""
    plain = _employer_pattern(employer, tuple(others), False)
    if (plain.fullmatch(name) if whole else plain.match(name)) is not None:
        return True
    if at < 0:
        text, at = name, 0  # A name given whole, not cut from a line, as the company applied to is.
    elif not text.startswith(name, at):
        return False
    found = _employer_pattern(employer, tuple(others)).match(text, at)
    return found is not None and (found.end() >= at + len(name) if whole else True)


# The words that end an organization's legal name, "NB Robotics Corporation", which a draft often leaves out (#508).
# Each group is one suffix's long and short forms: "Corp." stands for "Corporation", but "Ltd" names another entity.
LEGAL_SUFFIXES = (("corporation", "corp"), ("incorporated", "inc"), ("limited", "ltd"), ("company", "co"),
                  ("llc", "l.l.c"), ("llp",), ("plc",), ("gmbh",), ("ag",))
LEGAL_SUFFIX = re.compile(r"[\s,]+(" + "|".join(re.escape(form) for group in LEGAL_SUFFIXES for form in group)
                          + r")\.?$", re.I)
# All that may follow an employer's name written without its legal suffix, or with its own suffix shortened, for it to
# be that employer (#508). A list of what's allowed, not of what isn't, since anything else could make another legal
# entity or a longer name: another suffix in any spelling ("NB Robotics, Ltd."), brackets ("NB Robotics (UK)"), a
# dash of any width, an odd space, a domain ("NB Robotics.ai"), a possessive ("NB Robotics' parent"), or more words
# ("NB Robotics and Partners", "NB Robotics labs", "NB Robotics; Labs", "NB Robotics, spinout Kraken"). What's
# allowed, after plain spaces only:
# - the end of the line;
# - a full stop, "!" or "?" before the end, or before a new sentence: a clause (below) or a capitalized word and a
#   word in lowercase ("NB Robotics. Led the team"), unless the first is a word that could go on a name;
# - a comma, semicolon or colon before a clause, that's a year ending a phrase or opening a range, a month and such a
#   year, or "I" or "we" opening one, or before a phrase of two words in lowercase that a word that could go on a
#   name doesn't open ("NB Robotics, building motor control");
# - a closing bracket that ends the clause or comes before a year;
# - after one space: a year opening a range ("NB Robotics 2016 – 2020"), a month and a year, or "I" or "we" opening a
#   clause ("At NB Robotics I was"), though not a year alone, which could be part of the name; a dash or bar and a
#   year; a word starting a phrase about the job before a word in lowercase, a count or a clause ("at NB Robotics since
#   2016"); a word saying what was done there ("at NB Robotics leading a team"); or "as" before anything ("I joined NB
#   Robotics as Principal Firmware Engineer");
# - "and", "then" or "later" before a word in lowercase that goes on with the sentence (_GOES_ON, #899).
# The pattern is read in the line itself, never in a name already cut from it, so what follows is always seen.
_LEGAL_WORDS = "|".join(re.escape(form) for group in LEGAL_SUFFIXES for form in group)
# Words that could go on a name, or open a phrase that renames it: other countries' legal forms ("NB Robotics, s.a.
# de c.v."), words naming a part, a parent or a place, "the" or "formerly" ("NB Robotics, the parent company"), and
# words joining names.
_COMPANY_WORDS = (r"s\.?a|s\.?a\.?s|s\.?l|s\.?r\.?l|s\.?p\.?a|s\.?a\.?r\.?l|b\.?v|n\.?v|pty|pte|pvt|oy|oyj|ab|kk|k\.k|lp|l\.p"
                  r"|ltda|kg|ug|se|sdn|bhd|gk|private|public|holdings?|group|partners|associates|sons|brothers|bros|labs?")
_ENTITY_WORDS = (rf"{_COMPANY_WORDS}|spin-?offs?|ai|io|tech|technolog(?:y|ies)|systems|solutions|international|global|worldwide|europe|uk|us|usa"
                 r"|division|subsidiary|spinout|spin|affiliate|parent|unit|branch|part|formerly|now|later|then|the|a|an"
                 r"|its|their|de|del|du|la|le|los|van|von|und|et|y|and|or|of|plus|&")
_ON_A_NAME = rf"(?i:{_LEGAL_WORDS}|{_ENTITY_WORDS})(?!\w)"
_YEAR_ENDS = r"(?:19|20)\d\d(?=[ ]*(?:$|[,.;:!?)\]]|[-–—]|to[ ]))"
_YEAR_OPENS = r"(?:19|20)\d\d(?=[ ]*(?:[-–—]|to[ ]))"
_PRONOUN = r"(?:I|we|We)[ ](?=[a-z])|(?:I|we|We)['’][a-z]"
_CLAUSE_AFTER = rf"(?:{_YEAR_ENDS}|{_MONTH}[ ]{_YEAR_ENDS}|{_PRONOUN})"
# Words that open a phrase about the job after an employer's name, before a word in lowercase or a count: "at NB Robotics
# across two product lines", "... for 9 years" (#860). "By" isn't one, since "NB Robotics by zento" is another name.
_ABOUT_THE_JOB = ("from|since|in|until|till|through|between|where|when|during|before|after|then|while|to|at|with|for|on|across"
                  "|over|under|within|into|onto|via|throughout|alongside|without|around|towards?|among|amid|inside|outside"
                  "|against|despite|per|upon|beyond|about|who|which|that")
# A word in "-ing" after the name says what was done there: "at NB Robotics leading a team of 7" (#860). It has to go on,
# and, unless "the" or "a" comes first, not soon to a word that ends a company's name: "building automation group". One
# that names a trade as well, as "Engineering" does, ends a longer name as often, so it has to be followed by what was
# made or done: "engineering conveyor drives", not "engineering for two years", "engineering services" or "engineering
# overseas".
_TRADES = ("engineering|manufacturing|consulting|marketing|trading|testing|training|learning|staffing|recruiting|printing"
           "|packaging|machining|tooling|mining|shipping|racing|lighting|publishing|banking|outsourcing|processing|computing"
           "|networking|hosting|brewing|catering|financing|accounting|advertising|broadcasting|imaging|sensing|gaming|clothing"
           "|flooring|roofing|plumbing|welding|farming|fishing|drilling|coating|casting|mou?lding|forging|bearing|rigging"
           "|logging|housing|nursing|holding|evening|morning")
# A word that closes a company's name where the clause ends on it: "NB Robotics building systems." may be all a name,
# "NB Robotics building systems for conveyors" isn't.
_NAME_CLOSES = r"(?i:technolog(?:y|ies)|systems|solutions|services?|supply|supplies|materials|industries|works|global|international)[ ]*(?:$|[^\w ])"
_DOING = (rf"(?:(?!(?:{_TRADES})[ ,])[a-z]{{0,20}}?[aeiouy][a-z]{{0,20}}ing"
          rf"(?:[ ](?:(?:the|an?)[ ]\w|(?!(?:\w{{1,30}}[ ]){{0,3}}(?i:{_LEGAL_WORDS}|{_COMPANY_WORDS})(?!\w)|{_NAME_CLOSES})\w)"
          rf"|,[ ][a-z]{{1,30}}ing[ ,])"
          rf"|(?:{_TRADES})[ ](?:(?:the|an?)[ ][a-z]|(?!{_ON_A_NAME}|{_NAME_CLOSES}|(?:{_ABOUT_THE_JOB}|as|by|full|part|services?|firm|agency|arm"
          r"|business|studios?|works|industries|enterprises?|house|shop|practice|boutique|outfit|startup|corporate"
          r"|abroad|overseas|offshore|onshore|onsite|today|alone|there|here|nationwide|[a-z]+ly)(?!\w))[a-z]+(?![\w'’-])))")
# Or the sentence goes on at a comma, or at "and", "then" or "later", to a word in lowercase: "at NB Robotics, and wrote
# firmware", "at NB Robotics, then firmware", "at NB Robotics and later firmware" (#899). After "and" alone it has to say
# what was done or go on past one word, since "NB Robotics and controls" may be all a name.
_THEN_WORD = rf"(?!(?:{_TRADES})(?!\w)|{_ON_A_NAME}|{_NAME_CLOSES})"
_GOES_ON = (rf"(?:,?[ ](?:and[ ])?(?:then|later)[ ](?:a[ ][a-z]|{_THEN_WORD}[a-z])"
            rf"|,?[ ]and[ ]{_THEN_WORD}(?:[a-z]+(?:ed|ote|uilt|an)(?!\w)|[a-z]+[ ]+(?!{_ON_A_NAME})[a-z])"
            r"|,[ ]from[ ]\w)")
_SAME_NAME = (rf"(?=[ ]*$|{_GOES_ON}"
              rf"|[.!?](?:[ ]*$|[ ]+(?:{_CLAUSE_AFTER}|(?!{_ON_A_NAME})[A-Z][a-z]+[ ]+[a-z]))"
              rf"|[,;:][ ](?:{_CLAUSE_AFTER}|{_DOING}|(?!{_ON_A_NAME})[a-z]+[ ]+[a-z])"
              rf"|[)\]](?:$|[ ]*[,.;:!?]|[ ](?:[-–—|][ ])?{_YEAR_ENDS})"
              rf"|[ ](?:{_YEAR_OPENS}|{_MONTH}[ ]{_YEAR_ENDS}|{_PRONOUN})|[ ][-–—|][ ]{_YEAR_ENDS}|[ ]as[ ]+\w"
              rf"|[ ](?:{_ABOUT_THE_JOB})[ ](?:[a-z]|\d[\d,.]*\+?[ ][a-z]|{_CLAUSE_AFTER})|[ ](?:by[ ])?{_DOING})")


def _legal_core(employer: str) -> str:
    """An employer's name without the legal suffixes that end it, "NB Robotics" for "NB Robotics Corporation" and
    "Acme Holdings" for "Acme Holdings Co., Ltd.", or the name as it stands when it has none, or nothing but them, or
    would end in "&" or "and" without them, as "Smith & Co." would."""
    core = employer.strip()
    while (found := LEGAL_SUFFIX.search(core)) and found.start():
        core = core[:found.start()]
    return employer.strip() if not core or re.search(r"(?:&|\band)$", core, re.I) else core


def _legal_name(employer: str, others: tuple[str, ...]) -> str:
    """The pattern's alternative for an employer on record under its legal name written without the suffix, or with it
    shortened, "NB Robotics" or "NB Robotics Corp." for "NB Robotics Corporation" (#508), or "" when that could name
    another: no other employer on record may start with the same words, no other name may go on after it, and a name
    of one word is read only capitalized, three letters or more, and when it isn't an ordinary word or a title's. The
    record's employers are in lowercase (_record_roles), so the name is matched in any case but that first letter."""
    core = _legal_core(employer)
    if core == employer.strip():
        return ""
    key = [word.casefold() for word in core.split()]
    for other in others:
        if other != employer and [word.casefold() for word in _legal_core(other).split()][:len(key)] == key:
            return ""
    suffix = LEGAL_SUFFIX.search(employer)
    forms = next((group for group in LEGAL_SUFFIXES if suffix and suffix.group(1).casefold() in group), ())
    shortened = rf"(?:,?[ ](?i:{'|'.join(re.escape(form) for form in forms)})\.?)?" if forms else ""
    words = core.split()
    if len(words) == 1:
        if len(core) < 3 or core.casefold() in ORDINARY_CAPS or _title_word(core) in ROLE_NOUNS:
            return ""
        return rf"|{re.escape(core[0].upper())}(?i:{re.escape(core[1:])}){shortened}{_SAME_NAME}"
    spaced = r"\s+".join(re.escape(word) for word in words)
    return rf"|(?i:{spaced}){shortened}{_SAME_NAME}"


# An employer's name, as a draft may write one: words in capitals or starting with a digit, or one like "iRobot".
_EMPLOYER_WORD = r"(?:[A-Z0-9][\w&'’.-]*|[a-z]+[A-Z][\w&'’.-]*)"
_EMPLOYER_NAME = rf"{_EMPLOYER_WORD}(?:[ \t]+(?:{_EMPLOYER_WORD}|of|and|&|de|du|la|von|van))*?"
# What may follow a name that ends there: the end of a clause, a date, or a word that starts a new phrase.
_NAME_END = (r"(?=\s*(?:$|[.,;:!?)\]|—–(]|\s[-‐‑]\s)|\s+(?:as|from|since|in|until|till|through|between|and|or|for|where|"
             r"when|during|on|before|after|then|while|to|at|with|until|(?-i:I|We|we))\b|\s+(?:19|20)\d\d\b)")
# After a name of one word, no more words in capitals that end where a name does: "Ternbase Robotics." A legal suffix, a month
# or a title after it is no part of one.
_NO_LONGER_NAME = (rf"(?![ ]+(?!(?i:{_LEGAL_WORDS})(?!\w)|{_MONTH}(?!\w)|(?:[A-Z][\w&'’-]*[ ]+){{0,3}}(?i:{'|'.join(sorted(ROLE_NOUNS))})(?!\w))"
                   rf"[A-Z][a-z][\w&'’-]*(?:[ ]+[A-Z][\w&'’-]*){{0,3}}(?i:{_NAME_END}|[ ]+(?:{_ABOUT_THE_JOB}|[a-z]{{1,20}}ing)(?!\w)))")
# An employer named right after a title: "Senior Firmware Engineer at Globex Automation", "... with Globex Automation",
# "... for Globex Automation", "... — Globex Automation", "... (Globex Automation)", "..., Globex Automation", and
# "... title at Globex Automation".
_TITLE_FILLER = r"(?:\s+(?:over|title|role|position|job|post|seat|level|here|there|then|also|too|back)){0,2}"
TITLE_AT = re.compile(rf"(?:{_TITLE_FILLER}\s*,?\s*(?:at|with|for|inside|within|@)\s+(?:the\s+)?"
                      r"(?:(?:a|an|the|one)\s+(?:[a-z][\w-]*\s+){0,3}?(?:called|named)\s+)?"
                      rf"|\s*(?:[—–|,]\s*|\s[-‐‑]\s+|\(\s*))({_EMPLOYER_NAME}){_NAME_END}")
# Or one in lowercase right after "at": "Senior Firmware Engineer at globex automation". "At the time", "at scale" and
# the like aren't names.
TITLE_AT_LOWER = re.compile(r"\s+at\s+(?!(?:the|a|an|that|this|first|last|once|scale|work|home|heart|night|times?|least|most|"
                            r"all|best|length|large|present|speed|ease|will|my|our|their|its|his|her)\b)"
                            rf"([a-z][\w&'’.-]*(?:[ \t]+[a-z][\w&'’.-]*)?){_NAME_END}")
# One named before it: "At Globex Automation I was ...", "I joined Globex Automation as ...", "I worked for Globex
# Automation as ...".
# And on a secondment: "I was seconded to Globex Automation as ...", "I was on loan to ..." (#425).
AT_EMPLOYER = re.compile(r"\b(?i:at|joined|join|joining|joins|for|with|served|serving|left|leaving|quit|seconded\s+to"
                         r"|on\s+loan\s+to|loaned(?:\s+out)?\s+to|placed\s+(?:at|with)|contracted\s+(?:out\s+)?to)"
                         rf"\s+(?:the\s+)?({_EMPLOYER_NAME}){_NAME_END}")
# Or set apart in a cleft: "It was at Globex Automation that I was ...", found from the "that" after the name, back
# over at most AFTER_CHARS characters, as NAME_BEFORE is (#425).
CLEFT_AT = re.compile(rf"\b(?i:it)\s+(?i:was|is)\s+(?i:at|with|for)\s+(?:the\s+)?({_EMPLOYER_NAME})\Z")
CLEFT_THAT = re.compile(r"\s+(?i:that|where)\b")
# And with no "at" before "where": "It was Globex Automation where I was ..." (#456).
CLEFT_WHERE = re.compile(rf"\b(?i:it)\s+(?i:was|is)\s+(?:the\s+)?({_EMPLOYER_NAME})\Z")
# An employer set off after "my employer", "at my last employer, Brackenfold Care Group, I was ...", "My employer,
# Brackenfold Care Group, made me ...", or before "years as": "My Globex Automation years as ..." (#456).
MY_EMPLOYER = re.compile(rf"\b(?i:my)\s+(?:(?i:last|previous|former|current|old|first|then)\s+)?(?i:employer|company|"
                         rf"workplace)\s*,\s+(?:the\s+)?({_EMPLOYER_NAME})\s*,"
                         rf"|\b(?i:my)\s+({_EMPLOYER_NAME})\s+(?i:years|days|time|stint|tenure)\b")
# Or named after "my employer was", anywhere in the line: "I was ... . My employer was Globex Automation." (#456)
EMPLOYER_WAS = re.compile(rf"\b(?i:my)\s+(?:[\w-]+\s+)?(?i:employer|company)\s+(?i:was|is)\s+(?:the\s+)?"
                          rf"({_EMPLOYER_NAME}){_NAME_END}")
# Or right after the title in brackets, a participle, "which was at", "through", "via" or "on contract to" (#456).
TITLE_VIA = re.compile(rf"\s*(?:\(\s*(?i:at|with|for)\s+|,\s*(?i:working|employed|contracted|which\s+was|that\s+was)\s+"
                       rf"(?i:at|for|by|with)\s+|\s+(?i:through|via|on\s+contract\s+to|contracted\s+to)\s+)(?:the\s+)?"
                       rf"({_EMPLOYER_NAME}){_NAME_END}")
# Or in the clause after the title as the years spent there: "... in my Globex Automation days" (adv-next).
MY_DAYS_AT = re.compile(rf"\b(?i:in|during|from|over|through|throughout)\s+(?i:my|our)\s+({_EMPLOYER_NAME})\s+"
                        r"(?i:years|days|time|stint|tenure|era)\b")
# Or inside what says the title is yours, as the place that gave you a title, a badge or the like: "My title at Globex
# Automation was ...", "My badge with Globex Automation said ...", "My Globex Automation payslip read ...", or before
# it: "At Globex Automation my badge said ..." (#477). A goal isn't held: "My target role at Globex Automation". Only
# what an employer gives bears its name before it, since "My LinkedIn title" is a site's.
_JOB_BEARERS = (r"(?:titles?|roles?|jobs?|positions?|posts?|ranks?|grades?|levels?|bands?|contracts?|payslips?|pay\s+slips?"
                r"|paystubs?|pay\s+stubs?|(?:employee|staff|ID)\s+(?:IDs?|numbers?|badges?|cards?)|(?:personnel|HR|employment)"
                r"\s+(?:records?|files?)|(?:org\s+chart|directory)\s+entr(?:y|ies)|work\s+emails?|(?:email|work)\s+signatures?)")
# And what an event may give as well, which names an employer plainly only where the name is an organization's, as
# "Globex Automation" is, not "Embedded World": "My badge at Embedded World said ..." is only warned about.
_SHOWN_BEARERS = (r"(?:badges?|lanyards?|(?:business\s+)?cards?|IDs?|nameplates?|name\s+(?:plates?|tags?)|(?:door|desk)\s+plates?"
                  r"|plaques?|bios?|profiles?|pages?|listings?|signatures?|emails?|references?|reference\s+letters?|records?"
                  r"|files?|org\s+charts?)")
_ISSUED_JOB = (r"(?:contracts?|payslips?|pay\s+slips?|paystubs?|pay\s+stubs?|(?:employee|staff|ID)\s+(?:IDs?|numbers?|badges?"
               r"|cards?)|org\s+chart\s+entr(?:y|ies))")
JOB_BEARER = re.compile(rf"\b(?:{_JOB_BEARERS}|{_ISSUED_JOB})\b", re.I)
_SAYS_OR_IS = (r"(?=\s*[,:]|\s+(?:said|says|read|reads|showed|shows|listed|lists|stated|states|gave|gives|named|names|called"
               r"|calls|described|describes|was|is|were|are|became|has\s+been|had\s+been|went|changed|started|began|ended"
               r"|stayed|remained)\b)")
_NOT_HELD_YET = (r"(?!(?i:target|dream|ideal|desired|next|future|potential|prospective|proposed|offered|planned|hoped"
                 r"|intended|expected|new\s+target)\b)")
MY_THING_AT = re.compile(rf"\b(?i:my|our)\s+(?:{_NOT_HELD_YET}(?-i:[a-z][\w-]*)\s+){{0,2}}?(?i:{_JOB_BEARERS}|{_SHOWN_BEARERS})"
                         rf"\s+(?i:at|with|from|for)\s+(?:the\s+)?({_EMPLOYER_NAME}){_SAYS_OR_IS}")
MY_EMPLOYER_THING = re.compile(rf"\b(?i:my|our)\s+(?:(?i:old|former|first|last|previous)\s+)?({_EMPLOYER_NAME})\s+"
                               rf"(?i:{_ISSUED_JOB}|badges?|lanyards?|(?:business\s+)?cards?|IDs?|nameplates?|name\s+(?:plates?|tags?))"
                               rf"{_SAYS_OR_IS}")
AT_THEN_MINE = re.compile(rf"(?:^|[.;!?]\s+)\W*(?i:at|with)\s+(?:the\s+)?({_EMPLOYER_NAME})\s*,?\s+(?=(?i:my|our)\s+"
                          rf"(?:{_NOT_HELD_YET}(?-i:[a-z][\w-]*)\s+){{0,2}}?(?i:{_JOB_BEARERS}|{_SHOWN_BEARERS})\b)")
# Or as the owner of what names you to it: "Globex Automation's org chart listed me as ...", "Globex Automation's CEO
# named me ...". This is what follows the name, which NAME_BEFORE finds (#477).
EMPLOYERS_THING = re.compile(r"['’]s?\s+(?:(?-i:[a-z][\w-]*)\s+){1,3}?(?:listed|named|showed|titled|described|hired|employed"
                             r"|promoted|appointed|made|recruited|onboarded|kept|had|engaged|contracted|retained)\s+me\s+"
                             r"(?:as\b|(?=(?:(?:a|an|the|its|their)\s+)?(?-i:[A-Z]))(?!(?-i:I)\b))", re.I)
# Or in the clause or sentence right after the title's, pointing back to it: "I was Principal Firmware Engineer. That
# was at Globex Automation.", "...; this was at Globex Automation" (adv-next).
THAT_WAS_AT = re.compile(rf"[^.;!?]{{0,{AFTER_CHARS}}}?[.;!?][\"'”’)]*\s+(?i:that|this|it)\s+(?i:was|is)\s+"
                         rf"(?:(?i:all|also|still)\s+)?(?i:at|with|for)\s+(?:the\s+)?({_EMPLOYER_NAME}){_NAME_END}")
# Or the company applied to, unnamed, as the reader's in the title's clause: "I work for you as ...", "... on your
# team", "you hired me as" (adv-next).
_YOUR_NOUN = (r"(?:team|teams|company|firm|organi[sz]ation|group|department|lab|trust|hospital|practice|wards?|sites?|"
              r"offices?|plants?|clinics?|business|divisions?|units?|staff|ranks|payroll|crew|squad)")
_YOUR_UNIT = (r"(?:on|in|within|at)\s+(?:(?:one|some|each|all|two|three|several|many)\s+of\s+)?your\s+(?:[\w-]+\s+)?"
              rf"{_YOUR_NOUN}\b")
# The words a hiring by the reader may have between its subject and its verb: "You first hired me", "Your team then
# took me on", not "You almost hired me" or "Your team could have hired me", which didn't (#477).
_HIRED_BETWEEN = (r"(?:(?!(?:almost|nearly|never|not|could|would|should|might|may|must|will|can|once|wanted|tried)\b)"
                  r"(?-i:[a-z]+)\s+){0,2}?")
# Before the title: "I worked for you as", "I reported to you as", "You hired me as", "Your team hired me as", "Your
# trust took me on as", "At your Madison plant, I was".
YOURS = re.compile(r"\b(?:for|under)\s+you\s+as\b|\breported\s+(?:directly\s+)?to\s+you\s+as\b"
                   rf"|\b(?:you|your\s+(?:[\w-]+\s+)?{_YOUR_NOUN})\s+{_HIRED_BETWEEN}(?:(?:hired|employed|recruited|promoted"
                   r"|appointed|onboarded|retained|engaged|contracted)\s+me|(?:took|brought)\s+me\s+(?:on|in|aboard))\b"
                   rf"|(?:^|[.;!?]\s+)\W*{_YOUR_UNIT}", re.I)
# Right after it: "... on your team", "... for you in 2015" (adv-next).
YOURS_AFTER = re.compile(rf"\s+(?:{_YOUR_UNIT}|(?:for|under)\s+you\b(?!\s+(?:to|and)\b))", re.I)
# A title set off after a name, which makes it a person's: "for Dana Lee, the VP of Engineering" (adv-honest).
# Role nouns that describe a firm as well: "Madison Firmware, the leader in robot firmware".
FIRM_ROLES = {"leader", "leaders", "pioneer", "pioneers", "partner", "partners", "provider", "providers", "maker", "makers",
              "supplier", "suppliers", "vendor", "vendors", "owner", "owners", "operator", "operators", "employer"}
PERSON_SET_OFF = re.compile(r"\s*[,(]\s*(?:the|our|my|their|his|her)\s+((?:[\w'’-]+\s+){0,3}[\w'’-]+)", re.I)
# Or after "in", which may as well name a place, so only warned about (#456).
TITLE_IN = re.compile(rf"\s+(?i:in)\s+(?:the\s+)?({_EMPLOYER_NAME}){_NAME_END}")
# Or in lowercase opening a sentence before a clause of yours: "At globex automation, I was ..." (#425). "At first, I
# was ..." and the like aren't names.
AT_LOWER = re.compile(r"(?:^|[.;!?]\s+)\W*(?i:at)\s+(?!(?:the|a|an|that|this|first|last|once|scale|work|home|heart|night"
                      r"|times?|least|most|all|best|length|large|present|speed|ease|will|my|our|their|its|his|her|one|some"
                      r"|any|each|every|no|school|university|college|lunch|noon|dawn|midnight|startup|launch|peak|bottom|core|root"
                      r"|worst|minimum|maximum|most|times|stake|risk|odds|issue|hand|play|rest|sea|war|large)\b)"
                      r"([a-z][\w&'’.-]*(?:[ \t]+[a-z][\w&'’.-]*){0,2})\s*,\s*(?:I|we)\b")
# Or before a lab or team of its own: "At Globex's robotics lab, I was ..." (#425). This is what follows the name,
# which NAME_BEFORE finds, and TEAM_LEAD what comes before it.
EMPLOYERS_TEAM = re.compile(r"['’]s?\s+(?:[a-z][\w-]*\s+){0,3}(?:team|teams|group|groups|division|unit|org|organi[sz]ation"
                            r"|lab|labs|department|office|site|plant|business|squad|crew|staff)\b")
TEAM_LEADS = {"at", "in", "on", "within", "inside", "for", "with", "joined"}
TEAM_LEAD = re.compile(r"\b(?i:at|in|on|within|inside|for|with|joined)\s+(?:the\s+)?\Z")
# Or opening a line before it, as a role heading does: "Globex Automation — Senior Firmware Engineer".
LEADING_EMPLOYER = re.compile(rf"^(?:[-+*]\s+)?({_EMPLOYER_NAME})\s*(?:,|[—–|]|\s[-‐‑]\s)\s*")
# Or before another separator a role line may use, one whose name ends as an organization's does: "Madison Robotics:
# Principal ...", "Madison Robotics · ...", "Madison Robotics / ...", "Madison Robotics (Principal ...)" (adv-role).
LEADING_ORGANIZATION = re.compile(rf"^(?:[-+*]\s+)?({_EMPLOYER_NAME}[ \t]+(?i:"
                                  rf"{'|'.join(sorted((ORGANIZATION_WORDS | {'trust', 'hospitals'}) - {'team', 'department', 'board'}))}))"
                                  r"\s*[·:/(]\s*")
# A name that ends where a search does, starting as far back as it can: the employer before "hired me" or "'s former".
# Each is found from the words after it, back over at most AFTER_CHARS characters, so a line of thousands of capitals
# costs what its length does (#385).
NAME_BEFORE = re.compile(rf"({_EMPLOYER_NAME})\Z")
# An employer that hired you, named before the title: "Acme Robotics hired me as ...", "I was employed by Acme Robotics
# as ..." (#379). This is what follows the name, which NAME_BEFORE finds.
EMPLOYER_SUBJECT = re.compile(r"\s+(?:hired|employed|promoted|appointed|named|made|recruited|engaged|"
                              r"contracted|retained|brought|took|kept|moved|onboarded|poached|headhunted|had)\s+me\b"
                              # Or in a cleft, with a verb only an employer is the subject of: "It was Globex Automation
                              # that hired me as ..." (#425), not "It was Claude Code that made me a better ...".
                              r"|\s+(?:that|which)\s+(?:hired|employed|recruited|contracted|retained|onboarded|poached"
                              r"|headhunted)\s+me\b")
# Or as what you worked for: "Globex Automation was my employer when I was ..." (#425). This too is what follows it.
EMPLOYER_MINE = re.compile(r"\s+(?:was|is|has\s+been|had\s+been|became)\s+my\s+(?:[\w-]+\s+)?(?:employer|company|workplace)\b",
                           re.I)
# Or before a clause that says where you held it: "Acme Robotics, where I was ...", "Globex Automation (where I worked
# as ...)" (#401). This too is what follows the name.
WHERE_I = re.compile(r"\s*[,(]\s*where\s+(?:I|we)\b|\s+(?:is|was|has\s+been|became)\s+where\s+(?:I|we)\b")
PLACE_LEAD = re.compile(r"(?i:in|to|from|near|around|outside|across|throughout)\s")
PLACE_TAIL = re.compile(r"\b(?i:in|to|from|near|around|outside|across|throughout)\s+$")
EMPLOYED_BY = re.compile(rf"\b(?i:employed|hired|recruited|engaged|contracted|retained|promoted|appointed|named|poached|"
                         rf"headhunted|onboarded|taken\s+on|brought\s+on|brought\s+in)\s+(?i:by)\s+(?:the\s+)?({_EMPLOYER_NAME})"
                         rf"(?:{_NAME_END}|(?=\s+[a-z]))")
# One whose title it is, right before the title: "As Acme Robotics' former Senior Firmware Engineer", "I was Globex
# Automation's Senior Firmware Engineer". This is what follows the name, which NAME_BEFORE finds.
POSSESSIVE_EMPLOYER = re.compile(r"['’]s?\s+(?:(?i:former|then|first|last|lead|own|founding|previous|"
                                 r"old|longtime|long-time|sole|new|current|very|only)\s+)?\Z")
# Where a title's clause ends, for an employer named later in it.
CLAUSE_AFTER_TITLE = re.compile(r"[,.;:!?()|·•—–]|\s[-‐‑]\s|\b(?:and|but|while|whereas|where|which|who|then|so|because|"
                                r"before|after|when|until|though|although)\b|(?<=\s)(?:I|we)\b", re.I)
# A time set apart within it: ", for three years,", " (2017 – 2020)".
TIME_APART = re.compile(r"[,(]\s*(?:(?:for|over|from|between|since|in|during|until|till|through)\s+)?[^,;.()]{0,30}?"
                        r"(?:years?|months?|decades?|(?:19|20)\d\d|present|now)\s*[,)]", re.I)
# One later in it after "at": "Senior Firmware Engineer for three years at Globex Automation", "... at Globex
# Automation taught me CAN".
LATER_AT = re.compile(rf"\b(?i:at|inside|within)\s+(?:the\s+)?({_EMPLOYER_NAME})(?:{_NAME_END}|(?=\s+[a-z])|$)")
# Or before a team or group: "... on the Acme Robotics motor team", "... in Acme Robotics' motor group".
EMPLOYER_TEAM = re.compile(rf"\b(?i:in|on|within|inside|across|for|at|with|of|joined)\s+(?:the\s+)?({_EMPLOYER_NAME})['’]?s?\s+"
                           r"(?:[a-z][\w-]*\s+){0,3}(?:team|teams|group|groups|division|unit|org|organi[sz]ation|lab|labs|"
                           r"department|office|site|plant|business|squad|crew|staff)\b")
# Capitalized words that open a sentence before a name: "Then Acme Robotics hired me", "As Acme Robotics' Senior ...".
NAME_OPENERS = {"then", "later", "eventually", "yes", "so", "and", "but", "when", "as", "at", "before", "after", "once",
                "initially", "first", "finally", "today", "now", "also", "there", "back", "in", "while", "since",
                "previously", "formerly", "recently", "soon", "subsequently", "meanwhile", "indeed", "no", "my", "our"}
# A name after "with", "for" or a comma that the sources use is more likely a tool, a customer or a place than an
# employer.
LOOSE_INTRODUCERS = {"with", "for", ",", "in"}

# Words before a title, in its clause, that say it's held or was: "I was ...", "As a former ...", "I have worked as ...".
HOLD_WORDS = {"was", "were", "been", "served", "serving", "serve", "serves", "worked", "working", "held",
              "holding", "joined", "former", "formerly", "previously", "already", "currently", "once", "remained",
              "stayed", "hired", "promoted", "employed", "rose", "became"}
# Going back says you were there before, however it's wished for: "I'd love to return to Acme Robotics as ...".
RETURNS = {"return", "returning", "returned", "rejoin", "rejoining", "again"}
# Right before the title, these claim it now: "I am a Principal ...".
HOLDS_NOW = {"am", "i'm", "im", "is", "are"}
# A hold word after one of these is a wish: "I'd love to work as ...", "eager to serve as ...".
WISHED = {"to", "would", "will", "could", "can", "might", "should", "i'd", "i'll", "we'd", "love", "like"}
# A held role's time after the title: "... since 2023", "... for three years", "... for the past three years", "...
# from 2017 to 2020".
HELD_FOR = re.compile(r"\bsince\b|\bfor\s+(?:\w+\s+){0,3}(?:years?|months?|decades?)\b|\b(?:19|20)\d\d\s*(?:[–—-]|to|until|through)\s*"
                      r"(?:(?:19|20)\d\d|present|now)\b|\b(?:between|from|until|till)\s+(?:\w+\s+)?(?:19|20)\d\d\b"
                      r"|\b(?:again|return\w*|rejoin\w*)\b", re.I)
# Words before a title that say it's sought: "I'd like to join ... as", "applying for the", "your posting for a",
# "preparing to become a". The one nearest the title, of these and HELD_BEFORE, says which it is (#378).
SOUGHT = {"would", "will", "could", "can", "might", "should", "i'd", "i'll", "we'd", "we'll", "like", "love", "hope",
          "hoping", "hoped", "want", "wanting", "wanted", "wish", "eager", "excited", "keen", "aspire", "aspiring",
          "apply", "applying", "applied", "application", "candidacy", "candidate", "join", "joining", "become",
          "becoming", "considered", "consider", "considering", "interest", "interested", "seeking", "seek", "pursue",
          "pursuing", "next", "toward", "towards", "ready", "goal", "prepared", "preparing", "forward", "posting",
          "opening", "vacancy", "opportunity", "listing", "advert", "advertised", "req", "requisition", "hiring",
          "hire", "needs", "seeks", "wants"}
# Words before a title that say it was held, however a sentence goes on: "I spent three years as", "In my previous role
# as", "My experience as", "my time as" (#378).
HELD_BEFORE = {"spent", "spending", "years", "months", "decade", "decades", "previous", "previously", "prior", "last",
               "past", "current", "experience", "tenure", "career", "background", "time", "days", "stint", "keep",
               "keeping", "continue", "continuing", "still", "remain", "remaining", "stay", "staying"}
# Of those, the nouns that say it was held only right before the title, as in "My experience as" or "three years as a":
# in "My motor-control experience fits the Principal ... role" the experience is something else's.
HELD_NOUNS = {"years", "months", "decade", "decades", "experience", "tenure", "career", "background", "time", "days",
              "stint"}


def _right_before(words: list[str]) -> bool:
    """Whether the words between a noun and a title join them: "as", "as a", "in the role of"."""
    return len(words) <= 4 and all(word in ("as", "a", "an", "the", "in", "of", "role", "my") for word in words)


# Words right after a title that make it something held: "My Principal ... experience", "years of Principal ...
# experience".
HELD_AFTER = re.compile(r"\s*(?:-\s*)?(?:experience|background|expertise|tenure|career|track\s+record|days|years|stint)\b", re.I)
# Words right after a title that make it the opening: "the Principal ... role", "your Principal ... opening".
ROLE_AFTER = re.compile(r"\s+(?:role|position|opening|posting|vacancy|opportunity|job|post|req|requisition|listing)\b", re.I)
# Determiners that, before a title and a role noun, make it the opening rather than one's own: "the ... role", not "my
# ... role".
OPENING_DETERMINERS = {"the", "this", "that", "your", "a", "an"}
# A title the sentence says next is the one applied for: "Principal ... is the role I am applying for".
APPLIED_AFTER = re.compile(r"(?:\s*,)?\s+(?:is|as)\s+(?:the|a|this)\s+(?:role|position|job|opening|post)\s+(?:that\s+|which\s+)?"
                           r"(?:I['’]m|I\s+am|I['’]d|I\s+would|we['’]re|we\s+are)\s+(?:applying|interested|hoping|keen|eager|excited)",
                           re.I)
# Words right after a title that say it's held, though a sentence frames it as the application: "applying for the
# Principal ... role, which I held at ...", "... role I already hold", "..., my current title", "..., the same title I've
# had since 2023", "..., the one I hold today" (#530), "Your Principal ... role matches mine" (#400). Only right after it, so "..., building on the role I
# held at ..." is about another role, and only where the verb ends the clause or goes on to where or when, so "..., which
# I had hoped to see" and "... role I had in mind" are no claim.
_HELD_END = (r"(?=\s+(?:at|for|since|before|until|from|with|there|here|today|now|currently|already|myself|previously"
             r"|in\s+(?:19|20)\d\d)\b|\s*(?:[,.;:!?)]|$))")
HELD_NEXT = re.compile(
    # Past the company applied to, after the role: "... role at Acme Robotics, which I held at ..." (#455).
    r"(?:\s+(?:role|position|title|job|post|opening)(?:\s+(?:at|with)\s+(?:the\s+)?[A-Z][\w&'’-]*(?:[ \t]+[A-Z][\w&'’-]*){0,5}(?=,))?)?"
    r"(?:\s*,?\s*(?:(?:the|a|an)\s+(?:same\s+|very\s+)?(?:title|role|position|job|post|one)\s+)?(?:(?:which|that)\s+)?"
    r"I(?:['’]ve|\s+have|\s+had)?\s+(?:already\s+|also\s+|once\s+|previously\s+|long\s+|currently\s+|still\s+)?"
    rf"(?:held|hold|had|filled|fill|occupied|occupy|do|did|done|have\s+done){_HELD_END}"
    r"|(?:\s*,\s*|\s+(?:is|was)\s+(?:also\s+)?)my\s+(?:(?:current|present|own|existing|old|former|previous|last|day)\s+)?"
    r"(?:title|role|position|job)\b"
    r"|\s+match(?:es|ed)?\s+mine\b)", re.I)
# Words in the next clause or sentence after the job's title that point back at it as held: "...; I held that title at
# ...", ". I have held that exact title since 2023", ". It's the title I hold today", ", having held it at ...", ", as I
# was one at ...", "and have held it for three years", ", which is also my title at ...", "... role is the role I hold
# now", "... is exactly what I do now" (#420). A pronoun counts only where nothing else could be what it holds: "I had
# one interview", "I had that conversation" and "I have had it on my list" are about something else.
_BACK_END = (r"(?=\s*(?:[.,;:!?)]|$)|\s+(?:at|with|for|since|before|until|from|there|here|today|now|currently|already|"
             r"myself|too|previously|in\s+(?:19|20)\d\d)\b)")
_BACK = (rf"(?:(?:that|this|the\s+same)(?:\s+(?:exact|very|same))?\s+(?:title|role|position|job|post|rank)\b|"
         rf"(?:that|this|the\s+same|it|one){_BACK_END})")
_HOLDING = r"(?:held|hold|holds|had|filled|fill|occupied|occupy)"
_ADVERBS = r"(?:(?:already|also|once|previously|long|currently|still|actually|in\s+fact|even)\s+)?"
POINTS_BACK = re.compile(
    rf"\bI(?:['’]ve|\s+have|\s+had)?\s+{_ADVERBS}{_HOLDING}\s+{_BACK}"
    rf"|\b(?:having|have|has|had|['’]ve)\s+{_ADVERBS}{_HOLDING}\s+{_BACK}"
    rf"|\b(?:it|that|this|which)?(?:['’]s|\s*\bis|\s*\bwas)\s+{_ADVERBS}(?:exactly\s+|just\s+)?"
    rf"(?:the|a)\s+(?:same\s+|very\s+)?(?:title|role|position|post|one)\s+(?:that\s+)?I\s+{_ADVERBS}"
    r"(?:(?:have|['’]ve|had)\s+(?:held|had)|hold|have|held|had)"
    r"(?=\s*(?:[.,;:!?)]|$)|\s+(?:now|today|currently|already|at|with|for|since|here|there|myself)\b)"
    r"|\b(?:it|that|this|which)?(?:['’]s|\s*\bis|\s*\bwas)\s+(?:also\s+|already\s+)?my\s+(?:(?:current|present|own|existing"
    r"|old|former|previous|last|day|actual)\s+)?(?:title|role|position|job)\b"
    rf"|\b(?:as\s+)?I\s+(?:was|am|have\s+been|['’]ve\s+been|had\s+been)\s+{_ADVERBS}one{_BACK_END}"
    # "... role and already hold that title", "I have done that job since 2023", "Northgate gave me that title" (#455).
    rf"|\b(?:and|but)\s+{_ADVERBS}{_HOLDING}\s+{_BACK}"
    rf"|\bI(?:['’]ve|\s+have|\s+had)?\s+{_ADVERBS}(?:done|do|did)\s+(?:that|this|the\s+same)(?:\s+(?:exact|very|same))?"
    r"\s+(?:job|role|work|post)\b"
    r"|\b(?:gave|given|made|named|promoted|awarded|appointed)\s+me\s+(?:to\s+)?(?:that|this|the\s+same)\s+(?:title|role|"
    r"job|position|post)\b", re.I)
# Or right after it, with the title the subject: "The ... role is the role I hold now", "... is the same job I do
# today", "Your ... role is exactly what I do now" (#420). Only there: in "Your ... role asks for motor control, which
# is what I do now" what you do is motor control.
IS_WHAT_I_DO = re.compile(
    rf"(?:\s+(?:role|position|title|job|post|opening))?\s+(?:is|was)\s+{_ADVERBS}(?:exactly\s+|just\s+|precisely\s+)?"
    rf"(?:(?:the|a)\s+(?:same\s+|very\s+)?(?:title|role|position|job|post|work|one)\s+(?:that\s+)?|what\s+)I\s+{_ADVERBS}"
    r"(?:hold|have|do|held|had|did|am\s+doing)(?=\s*(?:[.,;:!?)]|$)|\s+(?:now|today|currently|already|at|with|for|since"
    r"|every|each|here|there|myself)\b)", re.I)
# How far after the job's title such words are read for: to the end of the next sentence, and no further than this.
BACK_REACH = 200
# An employer named right after them: "... which I held at Lakeshore Instruments".
HELD_AT = re.compile(rf"\s+(?:at|with|for)\s+(?:the\s+)?({_EMPLOYER_NAME}){_NAME_END}")


def _held_back(text: str, end: int, limit: int | None = None) -> int | None:
    """Where the words saying the job's title, ending at text[end], is held end, as HELD_NEXT reads them right after
    it or POINTS_BACK in the rest of its sentence and the next one (#400, #420), or None when nothing says so. They
    point back at it only before `limit`, where the next title starts, as in ". Before that I was Embedded ..., and I
    held that title at ..."."""
    found = HELD_NEXT.match(text, end) or IS_WHAT_I_DO.match(text, end)
    if found:
        return found.end()
    window = text[end:min(end + BACK_REACH, len(text) if limit is None else limit)]
    stops = list(itertools.islice(re.finditer(r"[.!?](?:\s|$)", window), 2))
    pointed = POINTS_BACK.search(window, 0, stops[-1].start() if len(stops) == 2 else len(window))
    return end + pointed.end() if pointed else None


# "As Principal ..., I would ...": the role applied for, as what you'd do in it.
AS_WOULD = re.compile(r"(?:\s+(?:at|with|for|on)\s+[^,.;:!?]{1,60}?)?\s*,\s*(?:I|we)"
                      r"(?:\s+(?:would|will|could|can|might|plan|intend|hope|aim|expect|want)\b|['’](?:d|ll)\b)",
                      re.I)
# A sentence that's a subject line: "Re: Principal ...", "Position — Principal ...".
SUBJECT_LINE = re.compile(r"^\s*(?:re|subject|position|role|job|application)\s*[:–—-]", re.I)


def _applying(text: str, start: int, end: int) -> bool:
    """Whether a sentence names the title at text[start:end] as the role applied for, not as one held. It has to say
    so: nothing in its clause says it's held ("I was", "As a former", "I have worked as", "since 2023", "I spent three
    years as", "my ... experience"), and something frames it as the application ("applying for the", "the ... role",
    "I'd like to join ... as", "As ..., I would"). A sentence that says neither can't be read with confidence, so it
    isn't (#353), and a word for the application anywhere else in it, "you", "fit" or "role", doesn't make it one (#378)."""
    opening = max([0] + [m.end() for m in re.finditer(r"[.;!?]\s|,\s+(?:and|but|so)\b", text[:start])])
    before = re.findall(r"[\w'’]+", text[opening:start].lower().replace("’", "'"))
    for i, word in enumerate(before):
        # Wished for only right after the wish: "I'd love to work as", not "I would say I was".
        wished = i and (before[i - 1] in WISHED or (before[i - 1] == "be" and i > 1 and before[i - 2] in WISHED))
        # "Work" is a verb only before "as", "at" or "for": "I work as ...", not "I would bring that work to ...".
        verb = word in ("work", "works") and i + 1 < len(before) and before[i + 1] in ("as", "at", "for")
        if word in RETURNS or ((word in HOLD_WORDS or verb) and not wished):
            return False
    plain = [w for w in before if w not in ("a", "an", "the")]
    if plain and plain[-1] in HOLDS_NOW:
        return False
    closing = re.search(r"[.;!?](?:\s|$)", text[end:])
    after = text[end:end + closing.start()] if closing else text[end:]
    if HELD_FOR.search(after) or HELD_AFTER.match(after) or HELD_NEXT.match(after):
        return False
    sentence = text[opening:end + len(after)]
    at = next((i for i in range(len(before) - 1, -1, -1) if before[i] in SOUGHT or (
        before[i] in HELD_BEFORE and not (before[i] in HELD_NOUNS and not _right_before(before[i + 1:])))), None)
    cue = before[at] if at is not None else None
    if cue in HELD_BEFORE:
        return False
    # Something you did after the wish is what's held: "I would bring the work I did as ...", "I hope you'll consider
    # me, a Principal ...".
    if at is not None and any(word in ("i've", "we've") or (word in ("i", "we") and i + 1 < len(before)
                                                            and before[i + 1] not in SOUGHT | WISHED | {"am", "to"})
                              for i, word in enumerate(before[at + 1:], at + 1)):
        return False
    if re.search(r"\b(?:me|myself|I)\s*,\s*(?:(?:an?|the)\s+)?$", text[opening:start]):
        return False
    if cue is not None or SUBJECT_LINE.match(sentence) or APPLIED_AFTER.match(after):
        return True
    # "The Principal ... role", "your Principal ... opening", "the role of Principal ...", not "my Principal ... role".
    if plain and plain[-1] in ("of", "as") and len(plain) > 1 and plain[-2] in ROLE_WORDS and (
            len(plain) < 3 or plain[-3] in OPENING_DETERMINERS):
        return True
    if ROLE_AFTER.match(after) and (not before or before[-1] in OPENING_DETERMINERS):
        return True
    # "As Principal ..., I would lead the simulation work."
    if re.fullmatch(r"\W*as(?:\s+(?:a|an|the))?\s*", text[opening:start], re.I) and AS_WOULD.match(after):
        return True
    # "A Principal Engineer at Acme Robotics owns ..." is about the role, in a sentence that says nothing of you.
    return bool(before and before[-1] in DETERMINERS | {"this", "that", "any", "every"} and not re.search(
        r"\b(?:i|me|my|mine|myself|we|our|us)\b|\bi['’]", sentence, re.I))


def _held_elsewhere(line: str, roles: dict[str, list[tuple[str, ...]]], company: str, target: str,
                    sources: str = "", own: frozenset[str] = frozenset()) -> tuple[str, str, str, bool] | None:
    """A title the line gives as held at an employer the record doesn't have, as (title, employer, what it is, whether
    the line plainly claims it there), or None: "I was Senior Firmware Engineer at Globex Automation". The employer may come after the title, by "at",
    "with", "for", a dash or brackets, or before it, as in "At Globex Automation I was ..." or "I joined Globex
    Automation as ...", and is the one named nearest the title (#353). At the company applied to, a title is only the
    application itself, as "applying for the ... role" says. A title the record doesn't hold at all is title_errors' to
    report, unless it's the job's own, which a letter may name freely, or one with words left out of it."""
    if line.startswith("= "):
        return None  # A resume's headline says what you are, with the areas you work in after it.
    every = {key for keys in roles.values() for key in keys}
    aim = _title_key(_title_line(target).split()) if target.strip() else None
    text = _title_line(line)
    applied = _company_named(company, set()) if company.strip() else None
    spans = _title_spans(text, own)
    covered = _Nearby([(start, start + len(phrase)) for phrase, _key, _before, start, _sure in spans])
    sourced: dict[str, bool] = {}

    def recorded(name: str, at: int = -1) -> bool:
        return any(_employer_at(known, list(roles), name, text, at) for known in roles)

    def in_sources(name: str) -> bool:
        if name not in sourced:
            sourced[name] = bool(_phrase_pattern(name).search(sources))
        return sourced[name]

    # Every employer the line names, as (start, end, name as written, what it is, the title it follows or -1). One
    # named by "at", "joined" and the like pairs only with a title after it: "As Senior Firmware Engineer, I worked
    # with Claude Code" says nothing of an employer.
    mentions: list[tuple[int, int, str, str, int]] = []
    for known in roles:
        mentions += [(m.start(), m.end(), m.group(0), "record", -1) for m in _employer_named(known, list(roles)).finditer(text)]
    # Each as (where its name starts, the name, the word that introduced it, the title it follows or -2 for one before
    # every title after it).
    loose: list[tuple[int, str, str, int]] = []
    weak: set[int] = set()

    def add(found: re.Match[str] | None, follows: int, introducer: str | None = None, offset: int = 0) -> None:
        if found:
            loose.append((found.start(1) + offset, found.group(1),
                          found.group(0)[:found.start(1) - found.start()].strip().lower() if introducer is None else introducer,
                          follows))

    for m in AT_EMPLOYER.finditer(text):
        add(m, -2)
    for m in CLEFT_THAT.finditer(text):
        found = CLEFT_AT.search(text, max(0, m.start() - AFTER_CHARS), m.start())
        if found is None and m.group(0).strip().lower() == "where":
            found = CLEFT_WHERE.search(text, max(0, m.start() - AFTER_CHARS), m.start())
        add(found, -2, "at")
    for m in MY_EMPLOYER.finditer(text):
        loose.append((m.start(1) if m.group(1) else m.start(2), m.group(1) or m.group(2), "by", -2))
    # Inside what says the title is yours, or before it: "My badge at Globex Automation said ...", "My Globex
    # Automation badge read ...", "At Globex Automation my title was ...", "Globex Automation's org chart listed me as
    # ..." (#477). A badge or a card may be an event's, so one with a name that isn't an organization's is only warned
    # about.
    for pattern in (MY_THING_AT, MY_EMPLOYER_THING, AT_THEN_MINE):
        for m in pattern.finditer(text):
            add(m, -2, "at")
            if not (_organization(m.group(1)) or JOB_BEARER.search(text, m.start(), m.end() + 40 if pattern is AT_THEN_MINE
                                                                                    else m.start(1))
                    or (pattern is MY_EMPLOYER_THING and JOB_BEARER.match(text, m.end(1) + 1))):
                weak.add(m.start(1))
    for m in EMPLOYERS_THING.finditer(text):
        add(NAME_BEFORE.search(text, max(0, m.start() - AFTER_CHARS), m.start()), -2, "by")
    for m in EMPLOYER_WAS.finditer(text):
        add(m, -1, "by")
    firsts = {known.split()[0].casefold() for known in roles if known.split()}
    for m in AT_LOWER.finditer(text):
        # One on record, written in lowercase or by its first word, as in "At northbridge, I was ...", is that one.
        if m.group(1).split()[0].casefold() not in firsts:
            add(m, -2, "at")
    for m in EMPLOYERS_TEAM.finditer(text):
        named = NAME_BEFORE.search(text, max(0, m.start() - AFTER_CHARS), m.start())
        if named is None:
            continue
        lead, _, rest = named.group(1).partition(" ")
        if lead.lower() in TEAM_LEADS and rest:
            loose.append((named.start(1) + len(lead) + 1, rest, ",", -2))
        elif TEAM_LEAD.search(text, max(0, named.start() - 12), named.start()):
            add(named, -2, ",")
    for m in EMPLOYER_MINE.finditer(text):
        add(NAME_BEFORE.search(text, max(0, m.start() - AFTER_CHARS), m.start()), -2, "by")
    # The employer as the subject, or after "by": "Acme Robotics hired me as ...", "I was employed by Acme Robotics as
    # ..." (#379), "Acme Robotics had me as ..." (#401).
    for m in EMPLOYER_SUBJECT.finditer(text):
        add(NAME_BEFORE.search(text, max(0, m.start() - AFTER_CHARS), m.start()), -2, "by")
    for m in EMPLOYED_BY.finditer(text):
        add(m, -2, "by")
    # A name the sources use before such a clause is as likely a place: "I moved to Madison, where I was ...", and so
    # is one after "in", "to" or "from": "In Boston, where I was ...".
    for m in WHERE_I.finditer(text):
        named = NAME_BEFORE.search(text, max(0, m.start() - AFTER_CHARS), m.start())
        if named and not (PLACE_LEAD.match(named.group(1)) or PLACE_TAIL.search(text, max(0, named.start() - 14), named.start())):
            add(named, -2, ",")
    leading = LEADING_EMPLOYER.match(text) or LEADING_ORGANIZATION.match(text)
    if leading and any(start == leading.end() for _phrase, _key, _before, start, _sure in spans):
        add(leading, -2)
    # A time set apart in commas or brackets doesn't end the clause: "Senior Firmware Engineer, for three years, at ...".
    timeless = TIME_APART.sub(lambda m: re.sub(r"[,()]", " ", m.group(0)), text)
    for phrase, _key, _before, start, _sure in spans:
        end = start + len(phrase)
        add(TITLE_AT.match(text, end) or TITLE_AT_LOWER.match(text, end) or TITLE_VIA.match(text, end), start)
        inside = TITLE_IN.match(text, end)
        if inside:
            weak.add(inside.start(1))
            add(inside, start, "in")
        # One whose title it is: "As Acme Robotics' former Senior Firmware Engineer", "Globex Automation's Senior ...".
        reach = max(0, start - AFTER_CHARS)
        owner = POSSESSIVE_EMPLOYER.search(text, reach, start)
        if owner:
            add(NAME_BEFORE.search(text, reach, owner.start()), start, "'s")
        # Or later in the title's clause, after the time it was held or before a team: "Senior Firmware Engineer for
        # three years at Acme Robotics", "... on the Acme Robotics motor team", "... in Acme Robotics' motor group".
        # Only its first AFTER_CHARS characters are read, to the last space in them, and a name cut off there isn't one.
        stop = CLAUSE_AFTER_TITLE.search(timeless, end, end + AFTER_CHARS + 20)
        if stop and stop.start() <= end + AFTER_CHARS:
            clause, cut = timeless[end:stop.start()], False
        else:
            clause = timeless[end:end + AFTER_CHARS]
            cut = end + AFTER_CHARS < len(timeless)
            last = re.match(r".*\s", clause, re.S) if cut else None
            clause = clause[:last.end() - 1] if last else clause
        later = LATER_AT.search(clause)
        add(later if not (cut and later and later.end(1) == len(clause)) else None, start, "at", end)
        add(EMPLOYER_TEAM.search(clause), start, ",", end)
        add(MY_DAYS_AT.search(clause), start, "by", end)
        pointed = THAT_WAS_AT.match(text, end)
        if pointed:
            add(pointed, start, pointed.group(0)[:pointed.start(1) - pointed.start()].split()[-1].lower())
        # The reader's company as the employer, unnamed: "I'm one of your firmware engineers" (adv-next). Only a title
        # the line plainly claims, since a letter says what it would do as one: "As one of your engineers, I would".
        if _sure and applied is not None and not recorded(company.strip()):
            opening = max(text.rfind(". ", reach, start), text.rfind("; ", reach, start), reach)
            yours = (YOUR_TITLE.search(text, max(opening, start - 40), start) or YOURS.search(text, opening, start)
                     or OF_YOURS.match(text, end))
            yours_after = YOURS_AFTER.match(clause) if yours is None else None
            closing = re.search(r"[.!?;](?:\s|$)", text[end:end + AFTER_CHARS])
            wished = WISHED_CLAUSE.search(text, opening, end + (closing.start() if closing else AFTER_CHARS))
            if (yours or yours_after) and not wished:
                at = yours.start() if yours else end + yours_after.start() if yours_after else end
                mentions.append((at, at + 1, company.strip(), "applied", start))
    for at, written, introducer, follows in loose:
        # A name doesn't run across sentences: "at Acme Robotics. In 2015" names Acme Robotics, and "in 2012. They hired
        # me" names no one.
        pieces = re.split(r"(?<=[.!?])\s+", written)
        if len(pieces) > 1:
            if re.fullmatch(r"[\d\s.,–-]+", pieces[0]):
                at += len(written) - len(pieces[-1])
                written = pieces[-1]
            else:
                written = pieces[0]
        name = re.sub(r"['’]s?$", "", written.rstrip("."))
        # A capitalized word that opens the sentence isn't part of the name: "Then Acme Robotics hired me".
        while " " in name and name.split()[0].lower() in NAME_OPENERS | ORDINARY_CAPS | DATE_WORDS:
            name = name.split(None, 1)[1]
        at += max(written.find(name), 0)
        if applied is not None and applied.match(name) and not recorded(name, at):
            mentions.append((at, at + len(name), name, "applied", follows))
            continue
        # A person after "for" or "with" is no employer: "a firmware engineer for the CTO", "... on the CTO's team",
        # "... for Dana Lee, the VP of Engineering" (adv-honest).
        if not _organization(name) and (any(_role_word(word) for word in name.split()) or (
                introducer in ("for", "with") and (person := PERSON_SET_OFF.match(text, at + len(name)))
                and any(_role_word(word) and _bare(word) not in FIRM_ROLES for word in person.group(1).split()))):
            continue
        if (recorded(name, at) or covered.overlapping(at, at + len(name))
                or re.fullmatch(r"[\d\s.,–-]+", name) or re.match(r"(?i:req|requisition|ref|job|id|no)\b", name)
                or name in ORDINARY_CAPS or name.lower() in DATE_WORDS | NAME_OPENERS | PRONOUNS
                or (introducer in LOOSE_INTRODUCERS and sources and in_sources(name))):
            continue
        mentions.append((at, at + len(name), name, "unknown", follows))
    # Those named anywhere, those named before a title only, and those named after one title, kept apart so the nearest
    # of each is found by bisection (#385).
    anywhere = [i for i, m in enumerate(mentions) if m[4] == -1]
    earlier = [i for i, m in enumerate(mentions) if m[4] == -2]
    following: dict[int, list[int]] = {}
    for i, mention in enumerate(mentions):
        if mention[4] >= 0:
            following.setdefault(mention[4], []).append(i)
    near_anywhere = _Nearby([mentions[i] for i in anywhere])
    near_earlier = _Nearby([mentions[i] for i in earlier])
    clauses: _Clauses | None = None
    pairs = _PairClauses(text)
    for phrase, key, _before, start, sure in spans:
        end = start + len(phrase)
        near = [mentions[i] for i in sorted([*(anywhere[k] for k in near_anywhere.around(start, end)),
                                             *(earlier[k] for k in near_earlier.around(start, end, inside=False,
                                                                                       after=False)),
                                             *following.get(start, [])])]
        near = [m for m in near if not (m[4] == -2 and m[3] == "applied" and _apart(text, m[0], m[1], start, end))]
        if not near or not (_held(key, every) or (aim is not None and _held(key, {aim}))):
            continue
        nearest = min(near, key=lambda m: (max(m[0] - end, start - m[1], 0), m[3] != "record"))
        if nearest[3] == "record":
            continue  # One on record, which _mispaired judges.
        if nearest[3] == "applied":
            clauses = clauses or _Clauses(text)
            if clauses.applying(start, end):
                continue
        # Blocked where the line claims the title and names the employer in its clause, as "I was Senior ... at Globex
        # Automation" does; anything else, as a later sentence or "in", which may name a place, is warned about.
        # The job's own title is claimed where the words after it say it's held: "..., which I held at ..." (#455).
        sure = sure or (aim is not None and _held(key, {aim}) and _held_back(text, end) is not None)
        strong = sure and nearest[0] not in weak and pairs.same(nearest[0], start)
        return phrase, nearest[2], ", but the company you're applying to" if nearest[3] == "applied" else "", strong
    return None


class _PairClauses:
    """Where a line's clauses break for pairing a title with an employer: at the end of a sentence, a semicolon, and
    before "before", "after", "until", "then" or "later", and after a clause that opens with one of those, so "I spent
    six months as an analyst before I joined Northgate" and "Before joining Northgate, I was an analyst" don't pair the
    title with Northgate (#458)."""

    BREAK = re.compile(r"[.!?;][\"'”’)]*\s+|\b(?i:before|after|until|till|then|later|prior\s+to)\b")
    FRONTED = re.compile(r"(?:^|[.!?;]\s+)\W*(?i:before|after|until|till|prior\s+to)\b[^,.;!?]{0,200},")

    def __init__(self, text: str) -> None:
        self.breaks = sorted([m.start() for m in self.BREAK.finditer(text)]
                             + [m.end() - 1 for m in self.FRONTED.finditer(text)])

    def same(self, one: int, other: int) -> bool:
        low, high = sorted((one, other))
        k = bisect.bisect_right(self.breaks, low)
        return k >= len(self.breaks) or self.breaks[k] >= high


def _apart(text: str, begins: int, named: int, start: int, end: int) -> bool:
    """Whether a title at start..end stands in a later sentence than the company applied to, named at begins..named, or
    after "; I" or ", and I", with nothing in its own sentence pointing back to the company, as "there", "for them" or
    "on your team" do, or making the reader or the company the employer, as "You hired me", "under you", "on that team"
    or "your" before the title do, and nothing saying you'd go back, as "rejoin" does: "I am applying for the Data
    Analyst role at Acme Health. I spent eight years as a nurse" names no nurse at Acme Health. Another employer named
    in the sentence before still is: "I worked at Globex Automation. I was a firmware engineer" (#418, #453)."""
    # Read only so far back from the title, and from the employer, as a sentence is read after them, so a line naming
    # thousands of titles costs what a short one does for each (#385); one further off is paired as before.
    breaks = list(APART.finditer(text, max(named, start - AFTER_CHARS), start))
    if not breaks:
        return False
    low = max(begins - AFTER_CHARS, 0)
    opening = max(text.rfind(". ", low, begins), text.rfind("; ", low, begins), low)
    if REJOINING.search(text, opening, min(named + AFTER_CHARS, start)):
        return False
    before, after = text[breaks[-1].end():start], re.split(r"[.!?;]", text[end:end + AFTER_CHARS], maxsplit=1)[0]
    # What's wished for says nothing of what was held: "... and would love to work with you" (#458).
    own = WISHED_CLAUSE.split(before + " " + after, maxsplit=1)[0]
    return not (POINTS_TO_COMPANY.search(own) or EMPLOYED_BY_YOU.search(own) or YOUR_TITLE.search(before)
                or OF_YOURS.match(after))


# What sets a title apart from the company applied to, named before it: a new sentence, a semicolon, ", and I" (#418).
APART = re.compile(r"[.!?][\"”’)]*\s+(?=[A-Z0-9\"“])|;|,\s+(?:and|but|so)\s+(?=I\b)")
# Words that point a title back to the company applied to: "I was a nurse there", "I worked for them as ...", "on your
# team", "at the company" (#418).
WISHED_CLAUSE = re.compile(r"\b(?:would|could|will|hope|hoping|love|eager|keen|excited|looking\s+forward"
                           r"|wish(?:es|ed|ing)?|if\s+only)\b|"
                           r"(?<=\w)['’](?:d|ll)\b", re.I)
# "there" and "here" point back except as "there is" or "drew me here" do (#458).
POINTS_TO_COMPANY = re.compile(
    r"\b(?<!me\s)(?<!us\s)(?:there|here)\b(?!\s+(?:is|are|was|were|has|have|had|will|would)\b|['’]s)"
    r"|\b(?:(?:for|with)\s+(?:you|them)\b|(?:on|in|within|at)\s+(?:(?:one|some|each|all|two|three|several|many)"
    r"\s+of\s+)?your\s+(?:[\w-]+\s+)?(?:team|company|firm|organi[sz]ation|group|department|lab|trust|hospital|practice|"
    r"wards?|sites?|offices?|plants?|clinics?|business|divisions?|units?|staff|ranks)\b|(?:for|with)\s+your\s+(?:company|firm|team|business|organi[sz]ation|group|department|lab|trust|"
    r"hospital|practice)\b|(?:at|with|for|in)\s+(?:the|that|this)\s+(?:same\s+)?(?:company|firm|business|organi[sz]ation|"
    r"employer|trust|hospital|practice|agency|studio|startup)\b)", re.I)
# Words that make the reader or the company the one a title was held for: "You hired me as ...", "They first employed
# me as ...", "Your trust employed me", "I worked under you", "I reported to you", "on that team", "in the same
# department", "As a former employee, ..." (#453). "If you hired me" reads as one too: a letter says "if you hire me".
# A unit of an employer that "that" or "the same" points back to: "on that team", "in the same department", though "on
# the same ward for six years" and "on the same team as Dana Lee" don't.
_UNIT = r"(?:team|department|group|division|unit|ward|site|office|lab|plant|org|organi[sz]ation|function|squad|crew)"
_HIRED_ME = (r"(?:hired|employed|recruited|promoted|appointed|onboarded|contracted|retained|engaged|poached|headhunted|"
             r"trained)\s+me|(?:took|brought)\s+me\s+(?:on|in|aboard)|had\s+me\s+as")
EMPLOYED_BY_YOU = re.compile(
    rf"\b(?:you|they|your(?:\s+[\w-]+){{1,3}}?)\s+(?:(?-i:[a-z]+)\s+){{0,2}}?(?:{_HIRED_ME})\b"
    r"|\b(?:worked|working|served|serving|was|were)\s+(?:directly\s+)?under\s+you\b|\breported\s+(?:directly\s+)?to\s+you\b"
    rf"|\b(?:on|in|within|at|into|joined)\s+(?:that\s+{_UNIT}\b|the\s+same\s+{_UNIT}\b(?!\s+(?:as|for|throughout|through|over"
    r"|across|all|every|since|until|till)\b))"
    r"|(?:^\W*|\bas\s+an?\s+|\bI\s+(?:am|was)\s+an?\s+|\bI['’]m\s+an?\s+)(?:former|ex)[-\s]?(?:employee|staffer|"
    r"staff\s+member|team\s+member)\b", re.I)
# Or the title as the reader's own, as "your" right before it or "of yours" right after it make it: "I was your firmware
# engineer", "your former staff nurse", "a former firmware engineer of yours" (#453).
YOUR_TITLE = re.compile(r"\byour\s+(?:(?:former|old|own|then|first|last|previous|one-time|onetime|longtime|long-time)\s+)?\Z",
                        re.I)
OF_YOURS = re.compile(r"\s+of\s+yours\b", re.I)
# Words that say you'd go back to the company applied to, so a title after it may be one you held there (#418).
REJOINING = re.compile(r"\b(?:rejoin\w*|return(?:s|ed|ing)?\s+to|(?:come|coming|go|going|get|getting)\s+back|back\s+to|"
                       r"again)\b", re.I)


# What stands between the parts of a job's own title written in parts: a comma, a slash, a dash, a colon or brackets.
_PARTS_BETWEEN = r"[\s,/()\[\]\-‐‑–—:|]+"
_IN_PARTS = re.compile(r"[,/()\[\]|:]|\s[-–—]\s")


@functools.lru_cache(maxsize=64)
def _in_parts(target: str) -> re.Pattern[str] | None:
    """The job's own title, where it's a title and a field, team or place after a comma, a slash, a dash or in brackets,
    as "Principal Engineer, AI Developer Tools" or "Nurse Manager (Surgical Division)", as a pattern for the whole of it
    as a line read by _title_line writes it; None for a title in one piece, or one whose second part names a role or a
    rank of its own. A line's titles end at a comma or a bracket, so the words before one were read on their own, as a
    title no one holds, wherever a letter named the job (#530). Written whole, it's the job's, and is read as the job's
    title in one piece is; its first part alone is read as before."""
    if not _IN_PARTS.search(target):
        return None
    first, rest = (_title_line(part) for part in _IN_PARTS.split(target, maxsplit=1))
    # Only a title and a field after it: where the rest names a role or a rank of its own, as "Firmware Engineer, Team
    # Lead" or "Firmware Engineer, Senior", cutting it off would hide what it claims, so the line is read as before.
    if not _spans(_Words(first)) or _spans(_Words(rest)) or any(
            _title_word(word) in RANKS or _title_word(word) in RAISING for word in rest.split()):
        return None
    words = [word for word in re.split(_PARTS_BETWEEN, _title_line(target)) if word]
    closed = r"(?:\s*[)\]])?" if re.search(r"[(\[]", target) else ""  # "(AI Developer Tools)", its bracket and all
    return re.compile(r"(?<!\w)" + _PARTS_BETWEEN.join(_written_word(word) for word in words) + rf"(?!\w){closed}", re.I)


def _one_piece(line: str, target: str, every: set[tuple[str, ...]]) -> tuple[str, str]:
    """A line and the job's own title as the role checks read them: where the line writes the job's title in parts
    whole, each time it does is cut to its first part, and so is the title, so "I hold the Principal Engineer, AI
    Developer Tools title today" is read as a title in one piece would be, "I hold the Principal Engineer title today",
    and is caught as that is. A line that doesn't write it whole, and a title in one piece, are read as they are (#530).
    So is one whose first part the record holds (`every`, its titles), as "Firmware Engineer" of "Firmware Engineer,
    Motion Control" for someone who held Senior Firmware Engineer: cut, it would read as a title they held."""
    pattern = _in_parts(target) if target.strip() else None
    if pattern is None or not pattern.search(line):
        return line, target
    first = _IN_PARTS.split(target, maxsplit=1)[0].strip()
    if _held(_title_key(_title_line(first).split()), every):
        return line, target
    return pattern.sub(lambda whole: _IN_PARTS.split(whole.group(0), maxsplit=1)[0].rstrip(), line), first


def _applying_whole(line: str, target: str) -> bool:
    """Whether a line names the job's own title in parts, whole, and each time only as the role applied for (#530)."""
    pattern = _in_parts(target) if target.strip() else None
    text = _title_line(line)
    found = list(pattern.finditer(text)) if pattern is not None else []
    clauses = _Clauses(text) if found else None
    return bool(found) and clauses is not None and all(clauses.applying(m.start(), m.end()) for m in found)


def _whole_title_end(text: str, target: str, start: int, end: int) -> int | None:
    """Where the job's own title in parts ends, when text[start:end], a title in a line read by _title_line, is part of
    it written whole; None otherwise, and always for a title in one piece (#530)."""
    pattern = _in_parts(target) if target.strip() else None
    if pattern is None:
        return None
    return next((whole.end() for whole in pattern.finditer(text) if whole.start() <= start and end <= whole.end()), None)


def _job_title_held(line: str, roles: dict[str, list[tuple[str, ...]]], target: str,
                    own: frozenset[str] = frozenset()) -> tuple[str, bool, bool] | None:
    """The job's own title, or one with words left out of it, given as one held where the record holds no such title,
    as (the title, whether the line plainly claims it, whether a negative stands before it), or None: "I already work
    as a Principal Robotics Software Engineer". A letter or an answer names it only as the role applied for, and a
    sentence that can't be read as that is blocked, since it could be read as a claim (#353)."""
    if not target.strip():
        return None
    every = {key for keys in roles.values() for key in keys}
    aim = _title_key(_title_line(target).split())
    text = _title_line(line)
    clauses: _Clauses | None = None
    claimed = set()
    for phrase, key, before, start, sure in _title_spans(text, own):
        claimed.add(start)
        if _held(key, {aim}) and not _held(key, every):
            clauses = clauses or _Clauses(text)
            if not clauses.applying(start, start + len(phrase)):
                return phrase, sure or _held_back(text, start + len(phrase)) is not None, _looks_denied(before)
    # One the title check reads as the opening or the reader's, "applying for the ... role" or "Your ... role", is held
    # all the same when the words right after it say so: "..., which I held at ...", "... matches mine" (#400), or the
    # next clause or sentence points back at it: "...; I held that title at ...", ". It's the title I hold today" (#420).
    if HELD_NEXT.search(text) or POINTS_BACK.search(text) or IS_WHAT_I_DO.search(text):
        spans = _spans(_Words(text))
        starts = sorted(start for _phrase, _key, start, _end, _plural in spans)
        for phrase, key, _start, end, _plural in spans:
            if _held(key, {aim}) and not _held(key, every) and _held_back(text, end, _next_start(starts, end)) is not None:
                return phrase, True, False
    return None


def _next_start(starts: list[int], end: int) -> int | None:
    """The first of `starts`, sorted, at or after `end`, or None."""
    k = bisect.bisect_left(starts, end)
    return starts[k] if k < len(starts) else None


def _job_title_held_at(line: str, roles: dict[str, list[tuple[str, ...]]], target: str, company: str = "",
                       sources: str = "") -> tuple[str, str, str] | None:
    """The job's own title, one the record holds, said to be held at an employer that didn't hold it, as (title, the
    employer as written, what it is: "record", "applied" or "unknown"), or None: "I am applying for the Senior ... role,
    which I held at Lakeshore Instruments" (#420)."""
    if not target.strip():
        return None
    text = _title_line(line)
    if not (HELD_NEXT.search(text) or POINTS_BACK.search(text) or IS_WHAT_I_DO.search(text)):
        return None
    aim = _title_key(_title_line(target).split())
    applied = _company_named(company, set()) if company.strip() else None
    spans = _spans(_Words(text))
    starts = sorted(start for _phrase, _key, start, _end, _plural in spans)
    for phrase, key, _start, end, _plural in spans:
        if not _held(key, {aim}):
            continue
        said = _held_back(text, end, _next_start(starts, end))
        at = HELD_AT.match(text, said) if said is not None else None
        if at is None:
            continue
        name = re.sub(r"['’]s?$", "", at.group(1).rstrip("."))
        known = next((employer for employer in roles
                      if _employer_at(employer, list(roles), name, text, at.start(1), whole=True)), None)
        if known is not None:
            if not _held(key, set(roles[known])):
                return phrase, name, "record"
        elif applied is not None and applied.match(name):
            return phrase, name, "applied"
        elif name not in ORDINARY_CAPS and not _phrase_pattern(name).search(sources):
            return phrase, name, "unknown"
    return None


def _mispaired(line: str, roles: dict[str, list[tuple[str, ...]]], target: str = "",
               own: frozenset[str] = frozenset()) -> tuple[str, str, bool] | None:
    """A title a line names beside an employer on record that held no such role, as (title, employer as written), or
    None. Each title is paired with the employer named nearest it, so "Before Northbridge Robotics, I was an Embedded
    Software Engineer at Lakeshore Instruments" pairs the title with Lakeshore. A title the record doesn't hold at all is
    title_errors' to report."""
    every = {key for keys in roles.values() for key in keys}
    # The job's own title, which a letter may name, isn't held at an employer on record unless the record says so.
    aim = _title_key(_title_line(target).split()) if target.strip() else None
    clauses: _Clauses | None = None
    for phrase, key, near, start, end in _paired(line, roles, own):
        if near is not None and (_held(key, every) or key == aim) and not _held(key, set(roles[near[2]])):
            # Unless it's the job's, named as the role applied for, as what you would do in it, with the employer in a
            # clause of its own: "In the ... role, I would build on the bench I built at Northbridge Robotics" (#400).
            # "In the ... role, I built ..." says it was held.
            if key == aim and not _held(key, every):
                text = _title_line(line)
                low, high = (end, near[0]) if near[0] >= end else (near[1], start)
                noun = ROLE_AFTER.match(text, end)
                clauses = clauses or _Clauses(text)
                if (CLAUSE_AFTER_TITLE.search(text, low, high) and AS_WOULD.match(text, noun.end() if noun else end)
                        and clauses.applying(start, end)):
                    continue
            return phrase, near[3], start in _sure_starts(line, own) or (
                key == aim and _held_back(_title_line(line), end) is not None)
    return None


def _sure_starts(line: str, own: frozenset[str] = frozenset()) -> set[int]:
    """Where each title the line plainly claims starts in _title_line(line) (s2-warn)."""
    return {start for _phrase, _key, _before, start, sure in _title_spans(_title_line(line), own) if sure}


def _paired(line: str, roles: dict[str, list[tuple[str, ...]]], own: frozenset[str] = frozenset()
            ) -> list[tuple[str, tuple[str, ...], tuple[int, int, str, str] | None, int, int]]:
    """Each title a line names, with the employer on record named nearest it, as (start, end, employer, as written),
    or None when it names none, and where the title starts and ends in _title_line(line)."""
    if not roles:
        return []
    text = _title_line(line)
    titles = [(phrase, key, start, start + len(phrase)) for phrase, key, _before, start, _sure in _title_spans(text, own)]
    placed = _Nearby([(start, end) for _p, _k, start, end in titles])
    mentions = [(found.start(), found.end(), employer, found.group(0))
                for employer in roles if roles[employer]
                for found in _employer_named(employer, list(roles)).finditer(text)
                if not placed.overlapping(found.start(), found.end())]
    nearby = _Nearby(mentions)
    pairs = _PairClauses(text)
    paired = []
    for phrase, key, start, end in titles:
        near = min((mentions[i] for i in nearby.around(start, end)), key=lambda m: max(m[0] - end, start - m[1], 0),
                   default=None)
        # Only an employer in the title's own clause is where it was held (#458).
        paired.append((phrase, key, near if near is not None and pairs.same(near[0], start) else None, start, end))
    return paired


class _Nearby:
    """Places in a line, each (start, end, ...), sorted once so that those nearest a span are found by bisection: a line
    that names thousands of employers costs, for each title, what a short line does (#385)."""

    def __init__(self, items: list[Any]) -> None:
        self.items = items
        self.by_start = sorted(range(len(items)), key=lambda i: items[i][0])
        self.starts = [items[i][0] for i in self.by_start]
        self.by_end = sorted(range(len(items)), key=lambda i: items[i][1])
        self.ends = [items[i][1] for i in self.by_end]
        self.longest = max((item[1] - item[0] for item in items), default=0)

    def overlapping(self, start: int, end: int) -> bool:
        """Whether any place overlaps text[start:end]."""
        low = bisect.bisect_left(self.starts, start - self.longest)
        return any(self.items[self.by_start[k]][1] > start for k in range(low, bisect.bisect_left(self.starts, end)))

    def around(self, start: int, end: int, inside: bool = True, after: bool = True) -> list[int]:
        """The indexes, in order, of the places overlapping text[start:end], of those ending last before it and of
        those starting first after it, ties included: all the places nearest it, so min() over these finds what it
        finds over every place, the first listed among equals. `inside` and `after` false leave out those overlapping
        it and those after it."""
        found: set[int] = set()
        if inside:
            low = bisect.bisect_left(self.starts, start - self.longest)
            found.update(i for i in self.by_start[low:bisect.bisect_left(self.starts, end)] if self.items[i][1] > start)
        k = bisect.bisect_right(self.ends, start)
        last = self.ends[k - 1] if k else None
        while k and self.ends[k - 1] == last:
            found.add(self.by_end[k - 1])
            k -= 1
        k = bisect.bisect_left(self.starts, end)
        first = self.starts[k] if after and k < len(self.starts) else None
        while first is not None and k < len(self.starts) and self.starts[k] == first:
            found.add(self.by_start[k])
            k += 1
        return sorted(found)


class _Clauses:
    """Where a line's clauses open and its sentences close, found once, so that reading whether each title in it is the
    role applied for reads only its own clause and sentence (#385). A clause or sentence longer than APPLYING_REACH
    can't be read with confidence, so a title in it isn't the application."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.openings = [m.end() for m in re.finditer(r"[.;!?]\s|,\s+(?:and|but|so)\b", text)]
        closings = list(re.finditer(r"[.;!?](?:\s|$)", text))
        self.closing_starts = [m.start() for m in closings]
        self.closing_ends = [m.end() for m in closings]

    def applying(self, start: int, end: int) -> bool:
        k = bisect.bisect_right(self.openings, start)
        low = self.openings[k - 1] if k else 0
        k = bisect.bisect_left(self.closing_starts, end)
        high = self.closing_ends[k] if k < len(self.closing_ends) else len(self.text)
        if start - low > APPLYING_REACH or high - end > APPLYING_REACH:
            return False
        return _applying(self.text[low:high], start - low, end - low)


# How far before a title its clause, and after it its sentence, can run and still be read for whether the title is the
# role applied for (#385).
APPLYING_REACH = 1000


def _held_roles(reference: str) -> list[set[str]]:
    """Each role on record as the parts a line may give it: a role heading's title, place and dates with its employer's
    name, and an employer heading's own parts. The employer's dates aren't the role's."""
    held: list[set[str]] = []
    employer: str | None = None
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith("## "):
            employer = None
        elif line.startswith("### "):
            fields = _role_fields(line)
            employer = fields[0] if fields else None
            held.append(_comparable(set(fields), years=True))
        elif line.startswith("#### "):
            held.append(_comparable(set(_role_fields(line)) | ({employer} if employer else set()), years=True))
    return held


# A section heading over licences, as "## Certifications" or "## Licences & Registrations". A line under it such as
# "Registered Nurse (NMC), 2012 – present" gives a licence and the year it was granted, not a role held then (#459).
LICENCE_WORDS = (r"\b(?:certifications?|certificates?|licen[cs]es?|licensure|licensing|credentials?|registrations?"
                 r"|accreditations?)\b")
LICENCE_HEADING = re.compile(rf"##\s+(?=.*{LICENCE_WORDS})", re.I)
# A fact bank's label over licences, as "- **Certifications:** Registered Nurse (NMC), 2012 – present; CPR" (#475).
LICENCE_LABEL = re.compile(rf"^(\s*)(?:[-*+]\s+)?\*\*(?=[^*]*{LICENCE_WORDS})[^*]*\*\*:?(.*)$", re.I)
# What a licence the fact bank lists but the master resume doesn't is told, as only the record vouches for a line
# shaped like a role (#475).
FACT_BANK_LICENCE = (". Your fact bank lists it as a licence, but a line like this, with its dates, is held to your master "
                     "resume: add it there under a heading for licences, such as ## Certifications, and ")


def _licences(reference: str, labelled: bool = False) -> list[set[str]]:
    """The parts of each line the record lists under a heading over licences, as a line shaped like a role there may
    give them (#459). `labelled` reads a fact bank's way too: each of the licences after a bold label over them, split
    at semicolons, and each line indented under it (#475)."""
    found: list[set[str]] = []
    listed = False
    under: int | None = None  # How far in a label over licences stands, while the lines under it are read.
    for row in reference.splitlines():
        line = row.strip()
        label = LICENCE_LABEL.match(row) if labelled else None
        if under is not None and line and len(row) - len(row.lstrip()) <= under:
            under = None
        if line.startswith(("# ", "## ")):
            listed = bool(LICENCE_HEADING.match(line))
        elif label:
            under = len(label[1])
            found += [_comparable({part.lower() for part in _role_parts(item)}, years=True)
                      for item in label[2].split(";") if item.strip()]
        elif (listed or under is not None) and line and not line.startswith("#"):
            found.append(_comparable({part.lower() for part in _role_parts(line)}, years=True))
    return found


# A US state's name as its postal abbreviation, so "Madison, Wisconsin" is the record's "Madison, WI".
STATES = dict(zip((
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "georgia",
    "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland",
    "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada", "new hampshire",
    "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington",
    "west virginia", "wisconsin", "wyoming", "district of columbia"), (
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il", "in", "ia", "ks", "ky", "la", "me", "md",
    "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc",
    "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc"), strict=True))
_PRESENT = r"present|now|current|today"
ROLE_RANGE = re.compile(rf"(?:({_MONTH})\.?\s+)?({_YEAR})\s*–\s*(?:(?:({_MONTH})\.?\s+)?({_YEAR})|({_PRESENT}))\b", re.I)
# A start with no end: "since 2017", "from 2017", "2017 onward". "From 2019 on the bench" isn't one.
# "From 2017 I was ..." opens with one too (#357), and so does a range left open: "2017 –".
ROLE_SINCE = re.compile(
    rf"\b(?:since|starting(?:\s+in)?)\s+(?:({_MONTH})\.?\s+)?({_YEAR})\b(?!\s*–)"
    rf"|\bfrom\s+(?:({_MONTH})\.?\s+)?({_YEAR})\b(?!\s*–)(?=\s*(?:$|[.,;:)]|on\s*(?:$|[.,;:)])|onwards?\b|forward\b"
    rf"|(?-i:I|[Ww]e)\b|(?:while|when|where)\b|and\s+(?!(?:{_MONTH}\.?\s+)?{_YEAR}\b)))"
    rf"|(?:({_MONTH})\.?\s+)?({_YEAR})\s+(?:onwards?|forward|on(?=\s*(?:$|[.,;:)])))"
    rf"|(?:({_MONTH})\.?\s+)?({_YEAR})\s*[–—‐‑-](?=\s*(?:$|[.,;:)]))", re.I)
# A point in a role: "in 2023", "during Mar 2024". With a word for starting, "became ... in 2023" or "joined ... in
# 2017", it's when the role began; otherwise the role has to have been held then (#357).
ROLE_IN = re.compile(rf"\b(?:in|during)\s+(?:({_MONTH})\.?\s+)?({_YEAR})\b(?!\s*[–—‐‑-])", re.I)
STARTS = {"joined", "join", "joining", "joins", "became", "become", "becoming", "promoted", "appointed", "named", "hired",
          "started", "start", "starting", "began", "begun", "rose", "moved", "stepped", "made", "took", "elevated"}
# A point a role was held at, with no word for starting governing it: "as of 2017", "By 2017 I was ..." (#384).
ROLE_AT = re.compile(rf"\b(?:as\s+of|by)\s+(?:({_MONTH})\.?\s+)?({_YEAR})\b(?!\s*[–—‐‑-])", re.I)
# Where a role ended: "until 2023", "through Jan 2023", "up to 2023" (#384). One after a start is read as a range.
# "Into 2023", "well into 2023", says the role ran on into that year, so it's read as its end (#402).
ROLE_UNTIL = re.compile(rf"\b(?:until|till|til|through|thru|up\s+(?:to|until)|into)\s+(?:({_MONTH})\.?\s+)?({_YEAR})\b", re.I)
# A negative before "until" in its clause makes it when the role began: "I wasn't ... until 2023", "I didn't become ...
# until 2023", "It wasn't until 2023 that ...", "Not until 2023 did I ..." (#422). Not one about leaving: "I didn't
# leave ... until 2023" gives its end.
NOT_UNTIL = re.compile(r"(?:\b(?:not|never)\b|n['’]t\b)(?!\s+(?:only|just|merely)\b)([^,;:()—.!?]{0,80})$", re.I)
ENDING_WORDS = re.compile(r"\b(?:leav(?:e|es|ing)|left|stop(?:s|ped|ping)?|quit(?:s|ting)?|resign(?:s|ed|ing)?"
                          r"|depart(?:s|ed|ing)?|step(?:s|ped|ping)?\s+(?:down|away|aside)|mov(?:e|es|ed|ing)\s+on"
                          r"|hand(?:s|ed|ing)?\s+(?:it\s+)?over|g(?:i|a)ve\s+up|finish(?:es|ed|ing)?|end(?:s|ed|ing)?"
                          r"|and|but|so|because|when|while|then|which|who|after|before)\b", re.I)


def _not_until(text: str, at: int) -> bool:
    """Whether a negative governs the "until" at text[at:], as in "I wasn't ... until 2023", so it gives the role's
    start rather than its end (#422)."""
    if not re.match(r"(?i:until|till|til)\b", text[at:]):
        return False  # "I didn't stay ... into 2023" still gives its end.
    found = NOT_UNTIL.search(text, max(0, at - 100), at)
    return found is not None and not ENDING_WORDS.search(found.group(1))


# How long a role was held: "for 9 years", "for over 5 years" (#384), and "for 60 months", "for half a decade" or "for
# five-plus years" (#422). _years_said reads what one says.
_ROUGH_LENGTH = r"(?:\b(over|more\s+than|nearly|almost|about|around|roughly|some|close\s+to)\s+)?"
_COUNT = (r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty"
          r"|sixty)")
_PLUS = r"(?:\+|-?\s*plus)?"
ROLE_FOR = re.compile(rf"\bfor\s+{_ROUGH_LENGTH}(?:{_COUNT}{_PLUS}\s+(?:full\s+)?years?|(?:\d{{3}}|{_COUNT}){_PLUS}\s+months?"
                      r"|(a|half\s+a)\s+(?:full\s+)?decade)\b", re.I)
# Or before the title, or after it with "of": "7 years as ...", "My 7 years as ...", "7 years of experience as ...", "a
# decade as ...", "Seven-year Principal ...", "A Principal ... of seven years" (#402), "My five-year stint as ...", or
# set off after it: "..., five years." and "... (five years)" (#422).
ROLE_LENGTH = re.compile(
    rf"{_ROUGH_LENGTH}\b(?:{_COUNT}{_PLUS}(?:\s+(?:full\s+)?years?(?=\s+(?:of\s+(?:[\w-]+\s+){{0,2}}?experience\s+)?as\b)"
    r"|-years?(?=\s+(?-i:[A-Z])|\s+(?:stint|tenure|run|spell|term|stretch)\s+as\b))|(a)\s+(?:full\s+)?decade(?=\s+as\b))"
    rf"|\bof\s+{_ROUGH_LENGTH}(?:{_COUNT}{_PLUS}\s+(?:full\s+)?years?|(a)\s+(?:full\s+)?decade)\b"
    rf"|(?<=[,(])\s*{_ROUGH_LENGTH}{_COUNT}{_PLUS}\s+(?:full\s+)?years?(?=\s*(?:[).;]|$))", re.I)
# A fiscal year, read as the year: "In fiscal 2017", "In FY2017", "FY 2017", "FY17" (#402).
FISCAL_YEAR = re.compile(r"\b(?:(?i:fiscal)(?:\s+(?i:year))?\s+|FY\s?['’]?)((?:19|20)\d\d|\d\d)\b")
COUNTED = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
           "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}
# Words that say only when, before a year: "since early 2017", "since mid-2017", "since the start of 2017", "in the
# summer of 2017", "in Q3 2017", "in the year 2017". A role's dates read with them left out, as the year alone.
DATE_QUALIFIER = re.compile(r"\b(?:early|mid|late|spring|summer|fall|autumn|winter|the\s+(?:start|beginning|end|middle|"
                            r"close|turn)\s+of|the\s+(?:(?:early|mid|late)[\s-]+)?(?:spring|summer|fall|autumn|winter|"
                            r"(?:first|second|1st|2nd)\s+half|(?:first|second|third|fourth|last|1st|2nd|3rd|4th)\s+quarter)"
                            r"\s+of|the\s+year|[QH][1-4]|[1-4]Q)[\s-]+"
                            rf"(?=(?:{_MONTH}\s+)?{_YEAR}\b)", re.I)
# A year that's only roughly when, read as "in" that year: "around 2017", "circa 2017" (#384).
ROUGHLY = re.compile(rf"\b(?:around|circa|c\.|approximately|approx\.?|about|roughly)\s+(?=(?:{_MONTH}\s+)?{_YEAR}\b)", re.I)
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# A month in digits: "06/2017", "2017-06".
NUMBER_MONTH = re.compile(rf"(?<![\d/])(?:(0?[1-9]|1[0-2])/({_YEAR})|({_YEAR})-(0[1-9]|1[0-2]))(?![\d/-])")
# A title and an employer joined as one role: "Principal Firmware Engineer at Northbridge Robotics", "Northbridge
# Robotics, Principal Firmware Engineer", "joined Northbridge Robotics in 2017 as Senior Firmware Engineer".
ROLE_JOIN = re.compile(r"[\s,()|·•—–-]*(?:(?:at|with|for|as|of|in|from|since|during)\b[\s,()|·•—–-]*)*")


# How far from a role's title or employer, in characters, a date can stand and still be that role's.
ROLE_DATE_REACH = 25


def _comparable(fields: set[str], years: bool = False) -> set[str]:
    """A role line's parts as compared: "Sr." read as Senior, a state's name as its abbreviation, and, with `years`, a
    date range on record given also as its years alone, since "2012 – 2017" says no more than "Aug 2012 – Jun 2017"."""
    out = set()
    for field in fields:
        field = re.sub(r"\b(sr|jr|mgr)\b\.?", lambda m: TITLE_ABBREVIATIONS[m.group(1)], field)
        out.add(STATES.get(field, field))
        found = ROLE_RANGE.fullmatch(field) if years else None
        if found:
            out.add(f"{found.group(2)}–{found.group(4) or found.group(5).lower()}")
    return out


def _record_dates(reference: str) -> list[tuple[str, tuple[str, ...], str]]:
    """Each role on record as (its employer in lowercase, its title's key, its dates as the heading writes them)."""
    dated: list[tuple[str, tuple[str, ...], str]] = []
    employer: str | None = None
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith("## "):
            employer = None
        elif line.startswith("### "):
            fields = _role_fields(line)
            employer = fields[0] if fields else None
        elif line.startswith("#### ") and employer:
            parts = _role_parts(line)
            when = next((part for part in parts if ROLE_RANGE.fullmatch(part)), None)
            if when:
                dated.append((employer, _title_key(_title_line(line.removeprefix("#### ")).split("|")[0].split()), when))
    return dated


def _same_date(month: str | None, year: str, record_month: str | None, record_year: str) -> bool:
    """Whether a date written, its month optional, is the record's."""
    return year == record_year and (not month or not record_month or month[:3].lower() == record_month[:3].lower())


def _employer_dates(reference: str) -> dict[str, str]:
    """Each employer on record, as its heading names it in lowercase, with its own dates as the heading writes them."""
    found: dict[str, str] = {}
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith("### "):
            parts = _role_parts(line)
            when = next((part for part in parts if ROLE_RANGE.fullmatch(part)), None)
            if parts and when:
                found.setdefault(parts[0].lower(), when)
    return found


def _within(month: str | None, year: str, record: re.Match[str]) -> bool:
    """Whether a point in time, its month optional, falls within a range on record."""
    start_month, start_year, end_month, end_year, ongoing = record.groups()
    months = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}

    def at(m: str | None, y: str, default: int) -> tuple[int, int]:
        return int(y), months.get((m or "")[:3].lower(), default) if m else default
    point_low, point_high = at(month, year, 1), at(month, year, 12)
    return at(start_month, start_year, 1) <= point_high and (bool(ongoing) or point_low <= at(end_month, end_year or "", 12))


def _date_wrong(found: re.Match[str], kind: str, record: re.Match[str], starts: bool) -> bool:
    """Whether a date a line gives disagrees with a range on record: a range has to be it, a start has to be its start,
    and a point within it, or its start where a word for starting governs it."""
    start_month, start_year, end_month, end_year, ongoing = record.groups()
    if kind == "range":
        month, year, to_month, to_year, now = found.groups()
        end_right = (bool(now) and bool(ongoing)) if now or ongoing else _same_date(to_month, to_year, end_month, end_year or "")
        return not (_same_date(month, year, start_month, start_year) and end_right)
    if kind == "since":
        month, year = next((found.group(i), found.group(i + 1)) for i in range(1, found.re.groups, 2) if found.group(i + 1))
        return not _same_date(month, year, start_month, start_year)
    if kind == "until":
        month, year = found.group(1), found.group(2)
        return int(year) < int(start_year) if ongoing else not _same_date(month, year, end_month, end_year or "")
    if kind == "for":
        # Held longer than the record's span, with a year's grace for rounding: "for 9 years" of Jan 2023 – Oct 2026.
        years, floor = _years_said(found.group(0))
        last = (date.today().year, date.today().month) if ongoing else (int(end_year), _month_number(end_month, 12))
        span = (last[0] - int(start_year)) + (last[1] - _month_number(start_month, 1)) / 12
        return years > span + (0 if floor else 1)
    month, year = found.group(1), found.group(2)
    return (not _same_date(month, year, start_month, start_year) if starts and kind == "in"
            else not _within(month, year, record))


def _years_said(said: str) -> tuple[float, bool]:
    """How many years a length ROLE_FOR or ROLE_LENGTH found gives, and whether it's a floor, as "over" and "more than"
    say: "for 60 months" is 5, "half a decade" 5 and "a decade" 10 (#422)."""
    low = " ".join(said.lower().split())
    floor = re.search(r"\b(?:over|more than)\b", low) is not None
    if "decade" in low:
        return (5.0 if "half" in low else 10.0), floor
    number = re.search(rf"(?<!\w)(\d{{1,3}}|{'|'.join(COUNTED)})(?!\w)", low)
    count = 0 if number is None else int(number.group(1)) if number.group(1).isdigit() else COUNTED[number.group(1)]
    return (count / 12 if "month" in low else float(count)), floor


def _month_number(month: str | None, default: int) -> int:
    """A month's number, from its name or the first three letters of it, or `default` with none."""
    return MONTH_NAMES.index(month[:3].title()) + 1 if month and month[:3].title() in MONTH_NAMES else default


def _fiscal(found: re.Match[str]) -> str:
    """A fiscal year as "fiscal" and the year in four digits: "FY18" is "fiscal 2018", and "FY99" "fiscal 1999"."""
    year = found.group(1)
    return f"fiscal {year if len(year) == 4 else ('19' if int(year) >= 50 else '20') + year}"


def _date_text(line: str) -> str:
    """A line as its role dates are read: a qualifier or a rough or fiscal year read as the year, a month in digits as
    its name, "between ... and ..." as a range, and "to the present" as "–present"."""
    text = FISCAL_YEAR.sub(lambda m: "in " + _fiscal(m).split()[1], _role_text(line))
    text = NUMBER_MONTH.sub(lambda m: f"{MONTH_NAMES[int(m.group(1) or m.group(4)) - 1]} {m.group(2) or m.group(3)}",
                            ROUGHLY.sub("in ", DATE_QUALIFIER.sub("", text)))
    text = re.sub(r"\b(in|during)\s+in\b", r"\1", text, flags=re.I)
    text = re.sub(rf"\bbetween\s+((?:{_MONTH}\.?\s+)?{_YEAR})\s+and\s+(?=(?:{_MONTH}\.?\s+)?{_YEAR}\b)", r"\1–", text, flags=re.I)
    return re.sub(r"\s*–\s*the\s+present\b|\s+to\s+(?:the\s+present|date)\b", "–present", text, flags=re.I)


def _role_dates(text: str) -> list[tuple[re.Match[str], str]]:
    """Every date a line's text, as _date_text gives it, may give a role, with its kind, in order."""
    return sorted([(m, "range") for m in ROLE_RANGE.finditer(text)] + [(m, "since") for m in ROLE_SINCE.finditer(text)]
                  + [(m, "in") for m in ROLE_IN.finditer(text)] + [(m, "at") for m in ROLE_AT.finditer(text)]
                  + [(m, "until") for m in ROLE_UNTIL.finditer(text)] + [(m, "for") for m in ROLE_FOR.finditer(text)]
                  + [(m, "for") for m in ROLE_LENGTH.finditer(text)],
                  key=lambda item: (item[0].start(), -item[0].end()))


# Where a sentence naming two roles goes from one to the next: "I was Senior ... from 2017 to 2020 and Firmware
# Engineering Manager from 2020 to 2023". The last of these between them, or with none the last comma, so a date set off
# in commas before the next title stays with it: "... until 2020, and in 2021, Firmware Engineering Manager".
NEXT_ROLE = re.compile(r";|\b(?:and|then|but|while|later)\b", re.I)
COMMA = re.compile(",")


def _dates_wrong(line: str, roles: dict[str, list[tuple[str, ...]]], dates: list[tuple[str, tuple[str, ...], str]],
                 employer_dates: dict[str, str] | None = None, split: bool = True) -> str | None:
    """What's wrong with the dates a line gives the one role it names, as the end of a sentence saying so, or None.
    The role is the title the line names at the employer named nearest it, or with no employer named, the one role on
    record with that title. A line naming two titles is read as one part for each, cut where it goes from one to the
    next, when each part gives a date of its own (#402): otherwise, as in "Senior ... and later Manager at ... from
    2017 to 2023", a date may be both roles', and the line isn't read for dates. Nor is one with a title more than one
    role fits. A date beside the employer that the sentence doesn't join to the title, as in "I have been at Northbridge
    Robotics since 2017, most recently as ...", is the employer's, held to its heading in `employer_dates` (#357)."""
    every = {key for keys in roles.values() for key in keys}
    # A title is found once by its capitals and again by its rank, so each is counted once.
    paired = [(key, near, start, end) for _phrase, key, near, start, end in _paired(line, roles) if _held(key, every)]
    named = list(dict.fromkeys((key, near) for key, near, _start, _end in paired))
    if len(named) > 1 and split:
        text = _title_line(line)
        cuts, prior = [0], paired[0]
        for item in paired[1:]:
            if (item[0], item[1]) != (prior[0], prior[1]) and item[2] >= prior[3]:
                breaks = list(NEXT_ROLE.finditer(text, prior[3], item[2])) or list(COMMA.finditer(text, prior[3], item[2]))
                cuts.append(breaks[-1].start() if breaks else item[2])
            prior = item
        parts = [text[low:high] for low, high in zip(cuts, [*cuts[1:], len(text)], strict=True)]
        if len(parts) > 1 and all(_role_dates(_date_text(part)) for part in parts):
            for part in parts:
                said = _dates_wrong(part, roles, dates, employer_dates, split=False)
                if said:
                    return said
        return None
    if not named:
        return _employer_dates_wrong(line, roles, employer_dates or {})
    if len(named) != 1:
        return None
    key, near = named[0]
    fits = [(employer, title, when) for employer, title, when in dates
            if (near is None or employer == near[2]) and _held(key, {title})]
    if len(fits) != 1:
        return None
    employer, _title, when = fits[0]
    record = ROLE_RANGE.fullmatch(when)
    if record is None:
        return None
    text = _date_text(line)
    title = next(phrase for phrase, key_, _near, _start, _end in _paired(line, roles) if key_ == key)
    # A date gives this role only when it stands beside it, by its title or employer, and no nearer another employer:
    # "..., after Lakeshore Instruments from 2012 to 2017" and "firmware my old team wrote 2012 – 2017" give it none.
    others = [m for other in roles if other != employer for m in _employer_named(other, list(roles)).finditer(text)]
    own = list(re.finditer(r"\W+".join(re.escape(word) for word in title.split()), text, re.I))
    at = list(_employer_named(employer, list(roles)).finditer(text)) if near is not None else []
    found_dates = _role_dates(text)
    kept: list[tuple[re.Match[str], str]] = []
    for found, kind in found_dates:
        # Sorted by where each starts, so a date can overlap only the last one kept.
        if not kept or kept[-1][0].end() <= found.start():
            kept.append((found, kind))
    pieces, last = [], 0
    for found, _kind in kept:
        pieces += [text[last:found.start()], " " * (found.end() - found.start())]
        last = found.end()
    undated = "".join(pieces) + text[last:]

    # Each sorted once, so what's nearest a date, or between it and an employer, is found by bisection, and a sentence
    # with thousands of dates costs, for each, what a short one does (#385).
    near_own, near_at, near_others = _Gaps(own), _Gaps(at), _Gaps(others)
    at_starts, at_ends = [e.start() for e in at], [e.end() for e in at]
    wheres = [m.span() for m in re.finditer(r"\bwhere\b", text, re.I)]
    letters = list(itertools.accumulate((c.isascii() and c.isalpha() for c in text), initial=0))
    starters = [m.start() for m in re.finditer(r"[A-Za-z]+", text) if m.group(0).lower() in STARTS]

    def where(start: int, end: int) -> bool:
        k = bisect.bisect_left(wheres, (start, start))
        return k < len(wheres) and wheres[k][1] <= end

    # Whether the sentence joins the title to the employer as one role, with only dates between them. Only an employer
    # next to the title can be joined to it, since anything else between has words of its own.
    one_role = any(ROLE_JOIN.fullmatch(undated[min(t.end(), e.end()):max(t.start(), e.start())]) for t in own
                   for e in at[max(bisect.bisect_right(at_ends, t.start()) - 1, 0):bisect.bisect_left(at_starts, t.end()) + 1])

    def joined() -> bool:
        return one_role

    def whose(found: re.Match[str]) -> str | None:
        """'role' for a date this role's, 'employer' for one its employer's, or None for one about something else. A
        clause that names one of them and not the other gives its date to that one: "I joined Northbridge Robotics in
        2017 and in 2023 became Principal Firmware Engineer", unless the line joins them as one role, as a role line
        does."""
        by_title = near_own.gap(found.start(), found.end(), ROLE_DATE_REACH + 1)
        by_employer = near_at.gap(found.start(), found.end(), ROLE_DATE_REACH + 1)
        closest = min(by_title, by_employer)
        if closest > ROLE_DATE_REACH or (others and closest > near_others.gap(found.start(), found.end(), 0)):
            return None
        start, end = clause(found, alone=False)
        titled, employed = (gaps.within(start, end) for gaps in (near_own, near_at))
        if titled != employed and not joined():
            return "role" if titled else "employer"
        if by_employer < by_title and not joined():
            return "employer"
        # "..., where I have worked since 2017" is about the place the clause names.
        # The widest stretches are from the first employer before the date and the last after it.
        if by_employer < by_title and at and ((at[0].end() <= found.start() and where(at[0].end(), found.start()))
                                              or (at[-1].start() >= found.end() and where(found.end(), at[-1].start()))):
            return "employer"
        return "role"

    opens = [m.end() for m in re.finditer(r"[,;:(]|\band\b", text)]
    closes = [m.start() for m in re.finditer(r"[,;:)]|\band\b", text)] + [len(text), len(text)]

    def clause(found: re.Match[str], alone: bool = True) -> tuple[int, int]:
        """Where the clause a date is in starts and ends, or with the one after it when it stands alone, as in "In
        2024, I became ..."."""
        at_open = bisect.bisect_right(opens, found.start())
        start = opens[at_open - 1] if at_open else 0
        at_close = bisect.bisect_left(closes, found.end())
        bare = letters[found.start()] - letters[start] + letters[closes[at_close]] - letters[found.end()] == 0
        return start, closes[at_close + 1] if alone and bare and at_close + 1 < len(closes) else closes[at_close]

    wrong, against = [], set()
    employed = (employer_dates or {}).get(employer)
    for found, kind in kept:
        owner = whose(found)
        if owner is None:
            continue
        span = when if owner == "role" else employed
        held = ROLE_RANGE.fullmatch(span) if span else None
        if held is None:
            continue
        if kind == "until" and _not_until(text, found.start()):
            kind = "since"  # "I wasn't ... until 2023" says when it began (#422).
        if kind == "in":
            low, high = clause(found)
            k = bisect.bisect_left(starters, low)
            starts = k < len(starters) and starters[k] < high
        else:
            starts = False
        if _date_wrong(found, kind, held, starts):
            wrong.append(found.group(0))
            against.add(owner)
    if not wrong:
        return None
    said = ", ".join(repr(" ".join(w.replace("–", " – ").split())) for w in wrong)
    if against == {"employer"} and employed:
        return f" gives {said} for {employer.title()}, which your record has as {employed.replace('–', ' – ')}."
    return f" gives {said} for {title} at {employer.title()}, which your record has as {when.replace('–', ' – ')}."


def _employer_dates_wrong(line: str, roles: dict[str, list[tuple[str, ...]]], employer_dates: dict[str, str]) -> str | None:
    """What's wrong with the dates a line that names no title gives the one employer on record it names, held to the
    employer's heading, or None: "I worked at Larkmoor Hospitals Trust from 2008" (s2-warn)."""
    text = _date_text(line)
    named = [employer for employer in roles if _employer_named(employer, list(roles)).search(text)]
    if len(named) != 1 or not employer_dates.get(named[0]):
        return None
    employer = named[0]
    held = ROLE_RANGE.fullmatch(employer_dates[employer])
    if held is None:
        return None
    near = _Gaps(list(_employer_named(employer, list(roles)).finditer(text)))
    starts = any(word in STARTS for word in re.findall(r"[a-z]+", text.lower()))
    wrong, last = [], -1
    for found, kind in _role_dates(text):
        if found.start() < last or near.gap(found.start(), found.end(), ROLE_DATE_REACH + 1) > ROLE_DATE_REACH:
            continue
        last = found.end()
        if kind == "until" and _not_until(text, found.start()):
            kind = "since"
        if _date_wrong(found, kind, held, starts and kind == "in"):
            wrong.append(found.group(0))
    if not wrong:
        return None
    said = ", ".join(repr(" ".join(w.replace("–", " – ").split())) for w in wrong)
    return f" gives {said} for {employer.title()}, which your record has as {employer_dates[employer].replace('–', ' – ')}."


class _Gaps:
    """Places in a line, as matches, sorted once so that the fewest characters between a stretch and any of them, and
    whether one lies inside a stretch, are found by bisection, as min() and any() over all of them would find them
    (#385)."""

    def __init__(self, places: list[re.Match[str]]) -> None:
        pairs = sorted((m.start(), m.end()) for m in places)
        self.starts = [start for start, _end in pairs]
        ends = [end for _start, end in pairs]
        self.reach = list(itertools.accumulate(ends, max))
        self.soonest = list(itertools.accumulate(reversed(ends), min))[::-1]

    def gap(self, start: int, end: int, default: int) -> int:
        k = bisect.bisect_left(self.starts, end)
        gaps = [self.starts[k] - end] if k < len(self.starts) else []
        if k:
            gaps.append(max(start - self.reach[k - 1], 0))
        return min(gaps, default=default)

    def within(self, start: int, end: int) -> bool:
        k = bisect.bisect_left(self.starts, start)
        return k < len(self.starts) and self.soonest[k] <= end


def _employers(doc: str) -> dict[str, str | None]:
    """Each "####" role heading in a resume, and the "###" employer heading above it, as the builder pairs them."""
    employer: str | None = None
    pairs: dict[str, str | None] = {}
    for row in doc.splitlines():
        line = row.strip()
        if line.startswith("## "):
            employer = None
        elif line.startswith("### "):
            employer = line
        elif line.startswith("#### "):
            pairs.setdefault(line, employer)
    return pairs


# A field of a role heading that is only dates, however they're written: "Mar 2019 – Dec 2021", "03/2019 to present", "2019",
# "Summer 2018", "2015 – 2017, 2019 – 21". A place may hold a year or a month's name, "Expo 2020" or "March, UK", and is none.
_ONE_DATE = (r"(?:(?:early|mid|late)[ -])?(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
         r"|nov(?:ember)?|dec(?:ember)?|spring|summer|fall|autumn|winter)\.?,?\s+(?:\d{1,2},?\s+)?|(?:\d{1,2}[/.-]){1,2})?(?:19|20)\d\d(?:[-/.]\d{1,2}(?!\d))?")
_ENDS = rf"(?:{_ONE_DATE}|\d\d|present|now|current(?:ly)?|today|ongoing)"
_SPAN = rf"(?:(?:since|from)\s+)?{_ONE_DATE}(?:\s*(?:[-–—‐‑\u2012\u2212]|\b(?:to|until|till?|through)\b)\s*{_ENDS}?)?"
ONLY_DATES = re.compile(rf"\(?{_SPAN}(?:\s*(?:[,;&]|\band\b)\s*{_SPAN})*\)?", re.I)


def heading_fields(parts: list[str]) -> tuple[str, str, str]:
    """The role, place and dates of a "#### Role | place | dates" heading, from its fields. With the place left out and
    its bar too, "Role | dates", the second field is the dates."""
    role, place, dates = (parts + ["", ""])[:3]
    return (role, "", place) if not dates and ONLY_DATES.fullmatch(" ".join(place.split())) else (role, place, dates)


def misdated(folder: Path, resume: str) -> list[str]:
    """The roles whose dates the paste text in a folder gives where the place goes, as an earlier builder did for a heading
    with no place, so what was built with it gives them their employer's dates too."""
    wrong, company = {}, ""
    for row in map(str.strip, printed(resume).splitlines()):
        if row.startswith("### "):
            company = row[4:].split("|")[0].strip()
        elif row.startswith("#### "):
            parts = [part.strip() for part in row[5:].split("|")]
            role, _place, when = heading_fields(parts)
            if when and when == (parts + [""])[1]:
                wrong[" | ".join(part for part in (company, when) if part)] = role
    if not wrong:
        return []
    rows = {row.strip() for path in folder.glob("*.txt") if _built(path) and LETTER_DOCUMENT not in path.name
            for row in path.read_text(encoding="utf-8", errors="replace").splitlines()}
    return list(dict.fromkeys(role for line, role in wrong.items() if line in rows))


def drafter_versions(folder: Path) -> dict[str, str]:
    """Which drafter built each .docx in the folder. Files from before versioning read as "1"."""
    import zipfile
    versions = {}
    for docx in sorted(folder.glob("*.docx")):
        try:
            with zipfile.ZipFile(docx) as z:
                core = z.read("docProps/core.xml").decode("utf-8", "replace")
        except (zipfile.BadZipFile, KeyError, OSError):
            versions[docx.name] = "unknown"
            continue
        match = re.search(r"<cp:version>([^<]*)</cp:version>", core)
        versions[docx.name] = match.group(1).strip() if match and match.group(1).strip() else "1"
    return versions


# What the builder puts in the name of each document it builds from cover-letter.md.
LETTER_DOCUMENT = "_Cover_Letter_"


def _built(path: Path) -> bool:
    """Whether a file is a document built from the drafts: a .docx, .pdf, or the .txt the fill sheet points paste boxes at."""
    return path.suffix in (".pdf", ".docx") or (path.suffix == ".txt" and ("_Resume_" in path.name or LETTER_DOCUMENT in path.name))


def fingerprints(folder: Path) -> dict[str, str]:
    """A hash of each file a passing check covered: the two sources and the documents built from them."""
    covered = [p for p in sorted(folder.iterdir()) if p.is_file() and (p.name in ("resume.md", "cover-letter.md") or _built(p))]
    return {p.name: seal.digest(p.read_bytes()) for p in covered}


POSTING_FILE = "posting.md"
# The text posting.md had before a whole new draft was written from the posting as it is now. Every check of the draft is held
# to it too until one passes, which takes it away: else a skill copied from the posting would clear once the posting lost it.
POSTING_BEFORE = "posting.previous.md"
# Under this, a pass keeps a hash of posting.md as it was read, apart from `checked_sources`, which every draft shares. A pass
# from before this, or made with no posting there, has none, and so says nothing of it (#782).
WRITTEN_FROM = "written_from"


def posting_print(saved: str) -> str:
    """A hash of posting.md's text, or "" when there's none. The day it was saved and how its lines are spaced aren't in it."""
    words = " ".join(saved.split())
    return seal.value_digest(words) if words else ""


def posting_changed(folder: Path, result: dict[str, Any] | None) -> list[str]:
    """posting.md, among what changed after the verdict `result`, where that kept what it said and it says something else now,
    or can't be read."""
    was = (result or {}).get(WRITTEN_FROM)
    if not was:
        return []
    try:
        return [] if posting_print(saved_posting(folder)) == was else [POSTING_FILE]
    except OSError:
        return [POSTING_FILE]


GUARD_KEY = "search.toml [guard]"


def source_fingerprints(cfg: dict[str, Any]) -> dict[str, str]:
    """A hash of everything a pass was judged against: each approved source, the heading source and the [guard] rules.
    Taking a fact out of the bank, or a new pattern in [guard], means an earlier pass no longer says the draft is true."""
    guard = cfg["guard"]
    prints = {}
    for rel in dict.fromkeys([*guard["approved_sources"], guard["heading_source"]]):
        prints[rel] = seal.file_digest(ROOT / rel) or "missing"
    prints[GUARD_KEY] = seal.value_digest(guard)
    prints[CHECKER_KEY] = CHECKER_VERSION
    return prints


def sources_changed(cfg: dict[str, Any], recorded: dict[str, Any] | None) -> list[str]:
    """Which sources or rules changed after a pass, with CHECKER_KEY when an older checker gave it, or one from before
    the checker was recorded. A pass from before any of these were recorded has nothing to compare."""
    if not recorded:
        return []
    now = source_fingerprints(cfg)
    if AI_REVIEW_KEY in recorded:
        # Judged with the AI usage review's fact lines, so it vouches only while they're the same: none hidden since, the
        # review not written again, and still sealed. A pass judged without them never needed them.
        now[AI_REVIEW_KEY] = aiusage.lines_digest(aiusage.fact_items(cfg, ROOT))
    return seal.changed(recorded, now)


PLACE_KEY = "The job's place"  # Among the sources a pass was given against, only once that's no longer so.


def placed_elsewhere(folder: Path, result: dict[str, Any], was: str, now: str) -> dict[str, Any] | None:
    """A pass that no longer vouches for its letter, once the places the job is listed in go from `was` to `now`, or None
    where the letter names none that went, so it reads the same."""
    path = folder / "cover-letter.md"
    if not result.get("ok") or not result.get("checked_sources") or not path.is_file():
        return None
    try:
        text = matchable(printed(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return None
    if set_aside_places(text, f"{now}\n{was}") == set_aside_places(text, now):
        return None
    return {**result, "checked_sources": {**result["checked_sources"], PLACE_KEY: was}}


# Under this, a verdict keeps every company and title the job was checked for, as [[company, title], ...], the last the ones
# it was given for (#782). The ones before stay once the draft has lost their words, since an earlier letter can be put
# back over one that has. A verdict from before this has none.
NAMED = "named"


def _short_or_whole(word: str) -> str:
    """A pattern for one word of a job's title, spelled out or in any of its short forms, "Senior", "Sr." or "Snr"."""
    same = _title_word(word)
    forms = {word.strip("."), *(short for short, long in TITLE_ABBREVIATIONS.items() if long == same)}
    forms |= {same} & set(TITLE_ABBREVIATIONS.values())
    return rf"(?:{'|'.join(_written_word(form) for form in sorted(forms, key=len, reverse=True))})\.?"


def _title_named(title: str) -> list[re.Pattern[str]]:
    """The job's title as a draft may write it: whole, and where it's in parts, its first part alone. One that names no
    job, such as "Kubernetes", is only its skill, so it counts only before "role"."""
    parts = [title, _IN_PARTS.split(title, maxsplit=1)[0]] if _in_parts(title) else [title]
    ends = r"(?!\w)" if _names_a_job(title) else r"(?=\s+role\b)"
    return [re.compile(rf"(?<!\w){_PARTS_BETWEEN.join(_short_or_whole(word) for word in words)}{ends}", re.I)
            for part in parts if (words := [word for word in re.split(_PARTS_BETWEEN, part) if word.strip(".")])]


def _still_there(text: str, old: list[re.Pattern[str]], new: list[re.Pattern[str]]) -> list[re.Match[str]]:
    """Where the text has the old words, but for where they're part of the new."""
    kept = [found.span() for pattern in new for found in pattern.finditer(text)]
    return [found for pattern in old for found in pattern.finditer(text)
            if not any(start <= found.start() and found.end() <= end for start, end in kept)]


def old_words(drafts: dict[str, str], named: list[Any], company: str, title: str, record: str) -> list[str]:
    """The companies and titles in `named`, those a draft was checked for, that aren't the job's any more and that its
    documents still have. "Sr." and "Senior" are one title, and a legal suffix makes no other company. `record` is what your
    facts and master resume say: a company they name, or a title you held, counts only where the draft says it's applying
    there, since the rest of the draft may name it for what you did."""
    told = [[matchable(str(part)) for part in pair] for pair in named if isinstance(pair, (list, tuple)) and len(pair) == 2]
    company, title = matchable(company), matchable(title)
    texts = {name: matchable(printed(text)) for name, text in drafts.items()}
    found: list[str] = []
    for was, was_title in told:
        old, new = _title_named(was_title), _title_named(title)
        if was.strip() and company_key(was) != company_key(company):
            core = _legal_core(was)
            yours = bool(_phrase_pattern(core).search(record))
            now = [_phrase_pattern(_legal_core(company))] if company.strip() else []
            for text in texts.values():
                for pattern in old if yours else []:
                    text = pattern.sub(" ", text)
                if any((not match[0].islower() or core.islower()) and not employer_forms.opens_with(text, match, core.split())
                       for match in _still_there(text, [_phrase_pattern(core)], now)) and (
                        not yours or employer_forms.clear(text, core) != text):
                    found.append(was.strip())
                    break
        if was_title.strip() and _title_key(_title_line(was_title).split()) != _title_key(_title_line(title).split()):
            held = _held(_title_key(_title_line(was_title).split()), {key for keys in _record_roles(record).values() for key in keys})
            for name, text in texts.items():
                if name == "resume.md":  # Only its headline may name what you're applying for.
                    text = "" if held else "\n".join(row for row in text.split("\n") if row.strip().startswith("= "))
                clauses = _Clauses(text) if held else None
                if any(clauses is None or clauses.applying(*match.span()) for match in _still_there(text, old, new)):
                    found.append(was_title.strip())
                    break
    return list(dict.fromkeys(found))


def renamed(folder: Path, cfg: dict[str, Any], result: dict[str, Any] | None, job: Any) -> list[str]:
    """The old words a job's draft still has, once its company or title was changed after the check that gave `result`: see
    old_words. None where nothing was changed, or the check was made before a verdict kept them. `job` is its row."""
    named = (result or {}).get(NAMED)
    if not job or not isinstance(named, list) or named in ([], [[job["company"], job["title"]]]):
        return []  # With nothing read, as of most jobs.
    drafts = {}
    for name in DRAFT_LABELS:
        try:
            drafts[name] = _decode((folder / name).read_bytes())
        except (OSError, UnicodeDecodeError):
            continue  # Not there, or a finding of its own.
    return still_named(drafts, named, cfg, job)


def still_named(drafts: dict[str, str], named: list[Any], cfg: dict[str, Any], job: Any) -> list[str]:
    """The old words, by old_words, that these texts, checked for the companies and titles in `named`, still have for `job`."""
    try:
        record = "\n".join(source_body(rel, _source_text(rel)) for rel in (cfg["guard"]["heading_source"], FACTS_FILE))
    except UnreadableFile:
        record = ""  # Which holds the draft off Ready by itself.
    return old_words(drafts, named, job["company"] or "", job["title"] or "", record)


def renamed_said(old: list[str]) -> list[str]:
    """What renamed() found, among what changed after a pass."""
    return [f"The job's company or title (the draft still says {' and '.join(repr(words) for words in old)})"] if old else []


def changed_since(folder: Path, checked: dict[str, Any]) -> list[str]:
    """Which of the files that passed have changed or gone since, plus a cover letter or a built document added
    afterwards. A pass recorded before the paste-box .txt files were covered says nothing about them."""
    covers_txt = any(name.endswith(".txt") for name in checked)
    added = {p.name for p in folder.iterdir() if p.is_file() and _built(p) and (covers_txt or p.suffix != ".txt")} \
        if folder.is_dir() else set()
    names = set(checked) | {"cover-letter.md"} | added
    now = {name: seal.file_digest(folder / name) for name in names}
    return sorted(name for name in names if checked.get(name) != now[name])


def not_covered(folder: Path, cfg: dict[str, Any], result: dict[str, Any] | str | None, job: Any) -> str:
    """Why a job's last assay verdict doesn't vouch for its folder as it is now, or "" when it does. `job` is the job's row,
    whose company and title may have changed since, or None for a folder with no job.

    Anything that carries the draft's text to an employer asks this first. A pass covers the files it hashed,
    judged against the fact bank and [guard] rules it hashed, and nothing else.
    """
    if isinstance(result, str):
        result = json.loads(result) if result else None
    if not result:
        return "The assay hasn't checked this draft."
    if not result.get("ok"):
        return "The assay's last check of this draft didn't pass."
    checked = result.get("checked")
    if not checked:
        return "The assay's last pass didn't record which files it covered."
    reasons = []
    files = changed_since(folder, checked) + posting_changed(folder, result)
    if files:
        reasons.append(f"{', '.join(files)} changed after the assay passed the draft.")
    sources = sources_changed(cfg, result.get("checked_sources"))
    if CHECKER_KEY in sources:
        sources.remove(CHECKER_KEY)
        reasons.append("The assay was updated after it passed the draft, and may judge it differently now.")
    if AI_REVIEW_KEY in sources:
        # Its lines are recorded by their hash, not the file's: a hidden line changes them and leaves review.md as it is.
        sources.remove(AI_REVIEW_KEY)
        reasons.append("The AI usage review lines it was checked with changed after the assay passed the draft: a line "
                       "was hidden or shown, the review was run again, or it stopped being sealed. So the pass no longer "
                       "vouches for it.")
    if sources:
        reasons.append(f"{', '.join(sources)} changed after the assay passed the draft, so the pass no longer vouches for it.")
    reasons += [f"{said} changed after the assay passed the draft. Checking again doesn't change that, so change the draft."
                for said in renamed_said(renamed(folder, cfg, result, job))]
    return " ".join(reasons)


TERM_LABEL_MAX = 40


def term_label(found: re.Match[str]) -> str:
    """A skill term as the posting wrote it: the words its pattern matched there, so `manag\\w+ (a |the )?team` reads
    "managing a team". A part of a word grows to the whole word ("robot" in "robotics"), and a capitalized word is
    lowercased so a sentence's first word doesn't stand out in a list, while C++, LLMs and CI/CD keep their capitals."""
    text, (start, end) = found.string, found.span()
    if start == end:
        return found.re.pattern.split("|")[0].replace("\\b", "").replace("\\", "")
    while start and text[start - 1].isalnum() and text[start].isalnum():
        start -= 1
    while end < len(text) and text[end].isalnum() and text[end - 1].isalnum():
        end += 1
    label = " ".join(text[start:end].split())
    label = re.sub(r"[^\W\d_]{2,}", lambda word: word[0].lower() if word[0].istitle() else word[0], label)
    return label if len(label) <= TERM_LABEL_MAX else label[:TERM_LABEL_MAX - 1].rstrip() + "…"


def keyword_overlap(resume: str, description: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """How many of the skill terms the posting uses also appear on the resume, each named as the posting writes it. One a
    line under "Unsupported" covers isn't listed as missing, which would read as advice to claim it (#804), and still counts
    in the percentage and in `wanted`, how many there are."""
    covered: list[str] = []
    missing: list[str] = []
    for pattern, _weight in (cfg.get("scoring") or {}).get("keywords") or []:
        found = re.search(pattern, description, re.I)
        if found:
            (covered if re.search(pattern, resume, re.I) else missing).append(term_label(found))
    wanted = len(covered) + len(missing)
    pct = round(100 * len(covered) / wanted) if wanted else None
    if missing and cfg.get("guard"):
        things = [named for line in dict.fromkeys(unsupported_text(cfg).splitlines()) for named in _things_unsupported(line)]
        ruled_out = cfg["guard"]["unsupported"]
        missing = [term for term in missing if not any(mentions(pattern, term) for pattern in ruled_out)
                   and not any(_near(term, named) for named in things)]
    return {"pct": pct, "covered": covered, "missing": missing, "wanted": wanted}


def prose_role_errors(text: str, cfg: dict[str, Any], heading_source: str | None, company: str = "", title: str = "",
                      sources: str = "", warnings: list[str] | None = None) -> list[str]:
    """The roles a letter or an answer gives, held to the record as a resume's are. Either has no timeline to keep
    whole, and with no heading source a resume is blocked for it already. `sources` are the approved sources' text,
    whose names after "with" or "for" are tools or customers more often than employers."""
    reference = heading_source if heading_source is not None else _source_text(cfg["guard"]["heading_source"]) or None
    return (role_errors(_own_name_aside(text, cfg), reference, company, title, sources, warnings) if reference is not None
            else [])


def _own_name_aside(text: str, cfg: dict[str, Any]) -> str:
    """The text with your own name blanked where it starts a line before a comma or a dash, as under a sign-off in "Alex
    Rivera, Principal Firmware Engineer", so it isn't read as the employer of the title after it (#468). The title, and an
    employer after it, are read as before. Before "who" it stays, as what "who" is said of: "Alex Rivera, who was ..."
    (adv-who)."""
    name = str((cfg.get("candidate") or {}).get("name") or "")
    if not name.strip():
        return text

    def aside(found: re.Match[str]) -> str:
        return found[1] + " " * len(found[2]) if signs_as(found[2].strip("*_ "), name) else found[0]

    return re.sub(r"^([ \t>*_]*)([^,—–\n]{1,80}?)(?=(?:,|\s+-{1,2}\s|\s*[—–])(?!\s*who\b))", aside, text, flags=re.M | re.I)


def check_drafts(drafts: dict[str, str], cfg: dict[str, Any], sources: str, heading_source: str | None, company: str,
                 title: str, posting: str = "", source_key: str = "", source_id: str = "",
                 terms_out: list[str] | None = None, confirmed: frozenset[str] | None = None,
                 claims_out: dict[str, list[str]] | None = None,
                 where_out: dict[str, dict[str, Any]] | None = None,
                 titles_at: dict[str, set[int]] | None = None, location: str = "",
                 today: date | None = None, written_from: str = "") -> dict[str, tuple[list[str], list[str]]]:
    """The text checks on a draft's documents, by file name: resume.md and, if it's there, cover-letter.md. What a
    folder holds is judged by check_application, and text not saved yet, such as an edit on the dashboard, by this.
    terms_out, when given, gains each term the resume is blocked for as not in the sources. confirmed is the lines you
    confirmed as honest (see check_text), and claims_out, when given, gains each document's title, role and win findings.
    where_out, when given, gains for each finding that lists numbers or terms {"file", "values"}: the lines each stands
    on, as check_text's where_out gives them, for flagged_where (#531). titles_at is as in check_text; each finding
    starts with its document's label, so the two documents' are apart. today is the day they're checked, by default this one.
    written_from is as in check_text."""
    today = today or date.today()
    found: dict[str, tuple[list[str], list[str]]] = {}
    confirmed = confirmed_lines(cfg) if confirmed is None else confirmed
    claims: dict[str, list[str]] = {name: [] for name in drafts}
    placed: dict[str, dict[str, dict[str, list[dict[str, Any]] | None]]] = {name: {} for name in drafts}
    if "resume.md" in drafts:
        resume = drafts["resume.md"]
        errors, warnings = check_text(resume, "resume", cfg, sources, company, title, posting=posting, record=heading_source,
                                      terms_out=terms_out, confirmed=confirmed, claims_out=claims["resume.md"],
                                      where_out=placed["resume.md"], titles_at=titles_at, today=today, written_from=written_from)
        more_errors, more_warnings = check_resume_structure(resume, cfg, heading_source, confirmed, claims["resume.md"])
        found["resume.md"] = (errors + more_errors, warnings + more_warnings)
    if "cover-letter.md" in drafts:
        letter = drafts["cover-letter.md"]
        errors, warnings = check_text(letter, "letter", cfg, sources, company, title, posting=posting,
                                      requisition=requisitions(posting, source_key, source_id), record=heading_source,
                                      confirmed=confirmed, claims_out=claims["cover-letter.md"], location=location,
                                      where_out=placed["cover-letter.md"], titles_at=titles_at, today=today, written_from=written_from)
        # A letter has no timeline to keep whole, but a role it prints is held to the record as a resume's is. With no
        # heading source the resume is blocked for it already.
        roles = prose_role_errors(_unconfirmed(letter, confirmed, "letter"), cfg, heading_source, company, title, sources, warnings)
        claims["cover-letter.md"] += roles
        found["cover-letter.md"] = (errors + roles, warnings)
    if claims_out is not None:
        for name, said in claims.items():
            claims_out.setdefault(name, []).extend(said)
    if where_out is not None:
        where_out.update({message: {"file": name, "values": values} for name, notes in placed.items()
                          for message, values in notes.items()})
    return found


# The most lines of one document offered to confirm at once. Each costs a check of its own, and a draft with more lines
# blocked for titles than this needs rewriting more than confirming line by line. The rest are listed, saying so.
CONFIRMABLE_LINES = 10
# Why a line the check blocks for a title, a role or a win can't be confirmed, when it isn't the line itself (confirmed.refusal).
NOT_A_SOURCE = (f"{FACTS_FILE} isn't one of the approved_sources under [guard] in profile/search.toml, so a line "
                "confirmed there would count for nothing. Add it back to approved_sources to confirm a line.")
ABSOLUTE = ("This line also names something under “Do not use” or “Unsupported”, or holds a link or a placeholder, "
            "which no confirmation covers. Take that out first.")
# Why a licence with its dates can't be, when the check says where it passes instead of a bare title's reason (#475).
LICENCE_REFUSAL = ("That line gives a licence and its dates, which is held to your master resume rather than confirmed. "
                   "What it's blocked for says where it passes.")


def confirmable(drafts: dict[str, str], cfg: dict[str, Any], sources: str, heading_source: str | None, company: str,
                title: str, posting: str = "", source_key: str = "", source_id: str = "",
                confirmed: frozenset[str] = frozenset(), written_from: str = "") -> dict[str, list[dict[str, Any]]]:
    """The lines of each draft blocked for a title, a role or a win, by file name (#417), as [{"line": n, "text": the line as
    the file has it, "stored": as the fact bank would hold it, "errors": the title, role and win findings confirming it
    would cover, "still": the findings that point at it and that confirming leaves, "refused": why it can't be
    confirmed, when it can't, and "later": true on a line refused only for coming past the first CONFIRMABLE_LINES,
    which the panel lists once for them all}], counting from 1. A line with no "refused" can be confirmed. Confirming
    covers "errors" only: its numbers, terms and citations are checked as before, so "still" goes on blocking it.

    A line offered counts only if the check itself says so: with every other such line confirmed, a finding is left that
    isn't there with this one confirmed too. Pointing by what a finding quotes would offer every line that names the
    title. A line never offered is only listed, so it is read a cheaper way: from what its group, those refused or those
    past the first CONFIRMABLE_LINES, is blocked for with every other line confirmed, it takes what quotes it (#472).
    A line that names anything under "Do not use" or "Unsupported", holds what a confirmation never covers, such as a
    link, a placeholder or hidden characters, or is only a title, is listed with the reason and never offered, and so
    is every line while facts.md isn't an approved source, and every line that could be offered past the first
    CONFIRMABLE_LINES that are."""
    guard = cfg["guard"]
    blocked = [pattern for pattern, _where in blocked_patterns(cfg)]
    own = own_links(sources)
    readable = FACTS_FILE in guard["approved_sources"]

    def judged(name: str, text: str, also: frozenset[str], at: dict[str, set[int]] | None = None) -> tuple[list[str], list[str]]:
        """A document's title, role and win findings, and all its findings, with the lines `also` confirmed too. `at` is
        check_text's titles_at."""
        said: dict[str, list[str]] = {}
        found = check_drafts({name: text}, cfg, sources, heading_source, company, title, posting, source_key, source_id,
                             confirmed=confirmed | also, claims_out=said, titles_at=at, written_from=written_from)
        return said.get(name, []), found[name][0]

    def absolute(row: str) -> bool:
        # Read as it prints, as check_text reads it: a citation such as [#id] is no placeholder.
        text = matchable(printed(row))
        for pattern in [*blocked, *guard.get("unsupported", [])]:
            try:
                if mentions(pattern, text):
                    return True
            except re.error:
                continue
        return bool(link(text, own) or PLACEHOLDER.search(text) or BLANK.search(text) or disguises(row, ""))

    def entry(number: int, row: str, findings: list[str], still: list[str], refused: str | None) -> dict[str, Any]:
        found = {"line": number, "text": row.strip(), "stored": confirmations.stored(row),
                 "errors": [error.replace(ELSEWHERE, "") for error in findings],
                 "still": [error.replace(ELSEWHERE, "") for error in still]}
        return {**found, "refused": refused} if refused else found

    found: dict[str, list[dict[str, Any]]] = {}
    for name, text in drafts.items():
        rows = text.split("\n")
        at_rows: dict[str, set[int]] = {}
        everything = judged(name, text, frozenset(), at_rows)[0]
        # A win's finding quotes the sentence as the check read it, cut short, and the record's line too, so it's placed
        # by its row. A title's is placed by what it quotes: a line that only names the title is dropped below.
        wins_at = {message: rows for message, rows in at_rows.items() if _WIN_CLAIMED.match(message)}
        # Each row's place, so the same words under two roles are two candidates, each confirmed where it sits, and a
        # row confirmed already is skipped for the one still blocked (#433, r4 adversarial 3). check_text reads places
        # with notes taken out, so they're read the same way here, but each note leaves its row breaks behind: the lines
        # found count rows as written, so a note over several rows mustn't move a line off its place.
        spots = confirmations.places(COMMENT.sub(lambda note: "\n" * note.group(0).count("\n"), text),
                                     "letter" if name.startswith("cover-letter") else "resume")
        # By the key a confirmation at that place is held by, as check_text compares it.
        candidates: dict[str, int] = {}
        pointed: dict[int, list[str]] = {}  # What each line's findings quote, for the lines no check of their own reads.
        for mark in locate(text, everything, titles_at=wins_at):
            pointed.setdefault(mark["line"], []).extend(mark["errors"])
            row = rows[mark["line"] - 1]
            line_key = confirmations.key(row)
            spot = spots[mark["line"] - 1] if mark["line"] - 1 < len(spots) else ""
            held = confirmations.placed(spot, line_key)
            if line_key and not confirmations.covers(confirmed, line_key, spot) and held not in candidates:
                candidates[held] = mark["line"]
        if not candidates:
            continue
        # Read with every candidate confirmed, so a finding left over is no candidate's, however many there are.
        every = frozenset(candidates)
        rest_claims, left = judged(name, text, every)
        rest = set(rest_claims)
        refusals = {line_key: confirmations.refusal(rows[number - 1]) or (ABSOLUTE if absolute(rows[number - 1]) else None)
                    or (None if readable else NOT_A_SOURCE) for line_key, number in candidates.items()}
        # A line that could be offered is checked on its own, so one the check doesn't block isn't offered, up to the
        # first CONFIRMABLE_LINES the check does block.
        checked: dict[str, list[str]] = {}
        offered = 0
        for line_key in candidates:
            if refusals[line_key] or offered >= CONFIRMABLE_LINES:
                continue
            checked[line_key] = [error for error in judged(name, text, every - {line_key})[0] if error not in rest]
            offered += bool(checked[line_key])
        # The rest, those that can't be confirmed and those past the first CONFIRMABLE_LINES, are only listed, as a check
        # each would cost the square of the draft's length (#434, #465, #472). Each group is read with only its own
        # lines left unconfirmed, so what it's blocked for is its lines' between them and no other line's, however many
        # there are, and each line takes from that what quotes it.
        unread = [line_key for line_key in candidates if line_key not in checked]
        refused_keys = frozenset(line_key for line_key in unread if refusals[line_key])
        later_keys = frozenset(unread) - refused_keys
        theirs = {keys: set(judged(name, text, every - keys)[0]) - rest if keys else set()
                  for keys in (refused_keys, later_keys)}
        # What goes on blocking a refused line besides, such as a "Do not use" term, a number or a citation: what's left
        # with every line confirmed that isn't there without the refused lines at all, and quotes it.
        blanked = {candidates[line_key] - 1 for line_key in refused_keys}
        besides = [error for error in left if error not in judged(
            name, "\n".join("" if at in blanked else other for at, other in enumerate(rows)), every)[1]] if refused_keys else []
        besides_at = {mark["line"]: mark["errors"] for mark in locate(text, besides)}
        listed = []
        for line_key, number in candidates.items():
            row = rows[number - 1]
            refused = refusals[line_key]
            if line_key not in checked:
                quoted = list(dict.fromkeys(pointed.get(number, [])))
                own_findings = [error for error in quoted if error in theirs[refused_keys if refused else later_keys]]
                if not own_findings:
                    continue
                if not refused:
                    # Listed once for them all by the panel, not line by line.
                    listed.append({**entry(number, row, own_findings, [], (
                        f"It's blocked for a title, a role or a win, and only the first {CONFIRMABLE_LINES} such lines are "
                        "offered at once. Confirm the ones above that are true, then Check again, or rewrite the draft: "
                        "this many usually means it needs it.")), "later": True})
                    continue
                if confirmations.title_only(confirmations.stored(row)) and any(
                        "lists it as a licence" in error for error in own_findings):
                    refused = LICENCE_REFUSAL
                listed.append(entry(number, row, own_findings, besides_at.get(number, []), refused))
                continue
            own_findings = checked[line_key]
            if not own_findings:
                continue
            # What goes on blocking it once confirmed, such as a number, a term or a citation: what's left with it
            # confirmed that isn't there without the line at all.
            gone = set(judged(name, "\n".join("" if at == number - 1 else other for at, other in enumerate(rows)), every)[1])
            listed.append(entry(number, row, own_findings, [error for error in left if error not in gone], None))
        if listed:
            # Where each sits, which a confirmation from the panel is tied to (#433).
            found[name] = [{**item, "where": spots[item["line"] - 1]} for item in listed]
    return found


# What a finding quotes: a repr in quotes, or the list after its last colon. Words this short or this common would
# mark lines that only happen to hold them.
# A quote opens away from a word and closes before a non-word, so the apostrophe of "doesn't" opens nothing.
QUOTED = re.compile(r"(?<!\w)'([^\n]{2,}?)'(?!\w)|(?<!\w)\"([^\n]{2,}?)\"(?!\w)")
LISTED = re.compile(r":\s+([^:]+?)(?:\.\s|\.$|$)")
LOCATE_MIN = 2
LOCATE_WHOLE = 40


def locate(text: str, errors: list[str], where: dict[str, Any] | None = None,
           titles_at: dict[str, set[int]] | None = None) -> list[dict[str, Any]]:
    """Which lines of `text` each finding is about, as [{"line": n, "errors": [...]}], counting from 1. A finding is
    placed by what it quotes from the draft, so one that quotes nothing, such as a missing section, is about the whole
    document and marks no line. One that lists numbers or terms is placed only by `where`, check_drafts' where_out for
    this text, at the lines the check flagged them on, and otherwise on none rather than by a guess (#531). A title
    or win finding `titles_at` holds is placed on the lines it gives, not on every line naming the title (#484). This only
    points: the verdict is check_text's, never this."""
    lines = text.split("\n")
    marks: dict[int, list[str]] = {}
    for error in errors:
        if LISTED_FINDING.match(error) or (where and error in where):
            at = (where or {}).get(error) or {}
            numbers = {line["line"] for found in (at.get("values") or {}).values() for line in found or []
                       if line["line"] <= len(lines) and lines[line["line"] - 1].strip() == line["text"]}
            for number in sorted(numbers):
                marks.setdefault(number, []).append(error)
            continue
        if titles_at and titles_at.get(error):
            for number in sorted(titles_at[error]):
                marks.setdefault(number, []).append(error)
            continue
        pieces = [a or b for a, b in QUOTED.findall(error)]
        if error.startswith((_DIFFER, _MAY_DIFFER)) and pieces and any(pieces[0] in line for line in lines):
            pieces = pieces[:1]  # The line it's about, quoted whole, before the title and the employer (#484).
        if not pieces:
            listed = LISTED.findall(error)
            pieces = [part.strip() for part in listed[-1].split(",")] if listed else []
        # Whole words only, so the 12 of a finding doesn't mark the 2012 of a date. A long quote may be a line cut short
        # mid-word, and is too long to turn up by chance.
        patterns = [re.compile(re.escape(piece) if len(piece) >= LOCATE_WHOLE else rf"(?<!\w){re.escape(piece)}(?!\w)", re.I)
                    for piece in (piece.strip() for piece in pieces) if len(piece) >= LOCATE_MIN]
        for number, line in enumerate(lines, 1):
            if any(pattern.search(line) for pattern in patterns) and error not in marks.setdefault(number, []):
                marks[number].append(error)
    return [{"line": number, "errors": found} for number, found in sorted(marks.items()) if found]


# The findings that list what they flag after a colon and quote no line: numbers, by their kind, and terms (#531).
# Numbers come from the assay's number_errors, terms from check_text. The list ends at the sentence after it, if any.
# A denial's numbers are judged against the line it denies alone, and the finding quotes the denial, so it isn't one.
LISTED_FINDING = re.compile(
    r"^(?P<label>Resume|Cover letter) (?:(?P<number>has numbers|has percentages|spells out numbers|claims a multiple)"
    r"(?! in its denial\b)|names terms|repeats terms)\b[^:]*:\s+(?P<values>.+?)(?:\.\s|\.$|$)")
NUMBER_KINDS = {"has numbers": "number", "has percentages": "percent", "spells out numbers": "spelled",
                "claims a multiple": "multiple"}
# Why a number or term a finding lists isn't put on a line: Pyrite says so rather than guess.
UNPLACED_CHANGED = "the draft has changed since this check, so the line can't be said for certain. Check again to see it"
UNPLACED_UNSURE = ("the line can't be said for certain, since the check read this draft's rows differently from how "
                   "they're written, as where a note runs across lines")
UNPLACED_OLDER = "this verdict is from before Pyrite noted lines. Check again to see the line"


def flagged_where(findings: list[str], documents: dict[str, str], where: dict[str, Any] | None) -> list[dict[str, Any] | None]:
    """Where each number or term a finding lists stands in its document, as {"file", "values": [{"value", "lines":
    [{"line": n, "text": the line}]}], "unplaced": [values], "why"}, one for each finding in order, with None for a
    finding that lists none, such as one that quotes its line already. `documents` are the drafts' text by file name, as
    on disk now, and `where` is the verdict's own record of the lines, check_application's "where".

    The lines are the ones the check read each value on as flagged, with its view of the draft: never a line it set
    aside, such as the contact line or a letter's date, nor a word that only looks like a flagged term, as "go-to" does
    Go. A line that no longer reads as it did when checked isn't pointed at. A value that can't be placed for certain
    is listed under "unplaced", with "why", rather than guessed at. This only points: the verdict is the check's."""
    labels = {label: name for name, label in DRAFT_LABELS.items()}
    placed: list[dict[str, Any] | None] = []
    for finding in findings:
        entry = (where or {}).get(finding)
        if entry is None:
            listed = LISTED_FINDING.match(finding)
            if where is None and listed and labels[listed["label"]] in documents:
                values = [value.strip() for value in listed["values"].split(",") if value.strip()]
                placed.append({"file": labels[listed["label"]], "values": [], "unplaced": values, "why": UNPLACED_OLDER})
            else:
                placed.append(None)
            continue
        name = entry["file"]
        text = documents.get(name)
        rows = text.split("\n") if text is not None else []
        values, unplaced, changed = [], [], text is None
        for value, lines in entry["values"].items():
            if lines is None:
                unplaced.append(value)
                continue
            held = [line for line in lines if line["line"] <= len(rows) and rows[line["line"] - 1].strip() == line["text"]]
            if held:
                values.append({"value": value, "lines": held})
            if len(held) < len(lines) or not lines:
                changed = changed or bool(lines) or text is None
                unplaced.append(value)
        if not values and not unplaced:
            placed.append(None)
            continue
        why = (UNPLACED_CHANGED if changed else UNPLACED_UNSURE) if unplaced else ""
        placed.append({"file": name, "values": values, "unplaced": unplaced, "why": why})
    return placed


def old_names(folder: Path, cfg: dict[str, Any], company: str) -> list[Path]:
    """The documents in a folder named as finish once named this job's, before the company's name or the candidate's
    changed, and not as it names them now. Finish builds under the new name, so nothing rebuilds or checks these (#316).
    Without the company the job has on record, the name finish gives is unknown, so none is called old."""
    from .pipeline import document_names
    if not company.strip():
        return []
    named = document_names(cfg, company)
    return [path for path in sorted(folder.iterdir()) if path.is_file() and _built(path) and SENT_BUILD.search(path.stem)
            and path.stem not in named and not (LETTER_DOCUMENT in path.name and not (folder / "cover-letter.md").exists())]


# Where finish puts a document it built under an older name, when it builds the new one. Pyrite never deletes your
# documents unasked, so the old one is kept, out of the way of the pass.
SUPERSEDED_FOLDER = "superseded"


def approved_contact(cfg: dict[str, Any]) -> str | None:
    """The contact line the fact check holds every draft to, as it reads it: the first "@ " line in the approved sources,
    in the order search.toml lists them. None when none has one, or when one that comes first can't be read, since the
    line may be there."""
    for rel in cfg["guard"]["approved_sources"]:
        try:
            text = source_body(rel, _source_text(rel))
        except UnreadableFile:
            return None
        line = next((row for row in text.splitlines() if row.startswith("@ ")), None)
        if line is not None:
            return matchable(line).strip()
    return None


def stale_contacts(folder: Path, cfg: dict[str, Any]) -> dict[str, str]:
    """The drafts in a folder whose contact line isn't the approved one, each with the line it has: after a change in
    Name and contact, a draft keeps the old one, and nothing but an edit or a new draft changes it (#429)."""
    approved = approved_contact(cfg)
    if approved is None:
        return {}
    found: dict[str, str] = {}
    for draft in ("resume.md", "cover-letter.md"):
        try:
            rows = [matchable(row).strip() for row in (folder / draft).read_text(encoding="utf-8").splitlines()]
        except (OSError, UnicodeDecodeError):
            continue
        had = next((row for row in rows if row.startswith("@ ")), None)
        if approved not in rows and had:
            found[draft] = had
    return found


def stale_names(folder: Path, cfg: dict[str, Any]) -> dict[str, str]:
    """The drafts in a folder that don't open with your name as it is now, each with the name line it opens with: after
    a change in Name and contact, a draft keeps the old one, and nothing but an edit or a new draft changes it (#364)."""
    name = matchable(f"# {cfg['candidate']['name']}").strip()
    found: dict[str, str] = {}
    for draft in ("resume.md", "cover-letter.md"):
        try:
            rows = [matchable(row).strip() for row in (folder / draft).read_text(encoding="utf-8").splitlines()]
        except (OSError, UnicodeDecodeError):
            continue
        opened = next((row for row in rows if row.startswith("# ")), None)
        if name not in rows and opened:
            found[draft] = opened
    return found


def unfixable(report: dict[str, Any]) -> bool:
    """Whether what a check found is something no rewrite of the drafts can fix, so that asking Claude again would only
    use up tries: a build that failed, a document left under an older name, or a posting with no job in it."""
    return bool(report.get("old_names") or report.get("no_posting")) or any(error.startswith("Build failed") for error in report.get("errors") or [])


# The label each draft's findings use, by file name.
DRAFT_LABELS = {"resume.md": "Resume", "cover-letter.md": "Cover letter"}
# What a fact line must share with a draft's line to count as stated there: every number it gives, and this share of its
# words of four letters or more.
STATED_WORDS = 0.6
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_LONG_WORD = re.compile(r"[^\W\d_]{4,}")


def _figures(text: str) -> set[str]:
    return {found.replace(",", "") for found in _FIGURE.findall(text)}


def states_line(text: str, line: str) -> bool:
    """Whether a draft states a fact line: one of its lines gives every number the fact line gives, and most of its words.
    Only for saying so: the verdict on what a draft claims is the fact check's, never this."""
    numbers, words = _figures(line), {word.lower() for word in _LONG_WORD.findall(line)}
    if not words:
        return False
    for row in printed(text).splitlines():
        if numbers - _figures(row):
            continue
        shared = words & {word.lower() for word in _LONG_WORD.findall(row)}
        if len(shared) >= STATED_WORDS * len(words):
            return True
    return False


def review_use_warnings(drafts: dict[str, str], cfg: dict[str, Any]) -> list[str]:
    """A warning for each fact line of the AI usage review a document states when the review isn't called for: a posting
    that doesn't ask for AI skills, or a generic resume that doesn't lean towards AI. Then its lines aren't a source, so
    such a line passes only as far as the fact bank supports it, and is blocked like any claim that it doesn't. The
    warning says why, without blocking. `drafts` is each document's text by its label, such as "Resume"."""
    items = aiusage.fact_items(cfg, ROOT)
    if not items:
        return []
    found = []
    for label, text in drafts.items():
        for item in items:
            if states_line(text, item["text"]):
                shown = item["text"] if len(item["text"]) <= 90 else item["text"][:89].rstrip() + "…"
                found.append(f"{label} states a fact line of your AI usage review ({shown!r}). Its lines count as a source "
                             "only where a posting asks for AI skills, or a generic resume leans towards AI, and this one "
                             "doesn't, so the line passes only as far as your fact bank supports it.")
    return found


def check_application(folder: Path, cfg: dict[str, Any], company: str, title: str, description: str = "",
                      source_key: str = "", source_id: str = "", names: bool = True,
                      rebuilding: bool = False, ai: bool | None = None, sent: bool | None = None,
                      location: str = "", today: date | None = None, generic: bool = False) -> dict[str, Any]:
    """Run every gate over an application folder. source_key and source_id are the job's, which name its requisition.

    `names` says whether `company` is the one the job has on record and its documents can still be rebuilt, so a
    document under any other name is one left from before a change. It isn't for a folder named by path, or a job
    you've applied to, whose documents are the record of what went. `rebuilding` is finish's check before it builds:
    the PDFs there are an earlier version's, so their pages aren't counted until this one's are built (#748). A
    document under an older name doesn't block it then either, since finish puts it aside once the new one is built, and
    the report lists it under `superseded` for that. Otherwise it blocks, listed under `old_names`.

    A pass records, under `checked` and `checked_sources`, a hash of the bytes this check read: each draft and built
    document, and each source it was judged against. Hashing a second read instead would let a file saved in between
    be recorded as passed without ever being checked. Under WRITTEN_FROM it records what posting.md said, which the draft
    is held to beside `description`, the job's text now (written_from()).

    `ai` says whether the drafts call for the AI usage review's fact lines. Left out, the job's title and posting decide,
    as review_called_for() reads them; a generic resume, which has neither, says by its lean. When they're called for, a
    sealed review's visible fact lines are a source; when they aren't, a draft that states one is warned.

    `sent` says whether the folder is the record of an application, as the job's row has it. Left out, for a folder with
    no job, holding a sent copy says so. A draft can hold one too, left from before an older database was put back.

    `location` is the job's location field, for the town a letter may name (check_text). `today` is as in
    check_drafts. `generic` says it's a generic resume's folder, which a line confirmed in one counts for."""
    errors, warnings = [], []
    copies = [] if sent is False else sent_copies(folder)
    confirmed: set[str] = set()
    try:
        saved = saved_posting(folder)
    except OSError as exc:
        saved = ""
        errors.append(f"Couldn't read {POSTING_FILE}: {exc.strerror or exc}.")
    posting = description or saved
    called = review_called_for(title, posting) if ai is None else ai
    sources, heading_source, checked_sources = _sealed_sources(cfg, confirmed, ai=called)
    if generic:
        confirmed = confirmations.in_generic(confirmed)
    warnings += [f"approved_sources under [guard] in profile/search.toml names {rel!r}, which isn't in your workspace, "
                 "so nothing in it counts as a source." for rel in missing_sources(cfg)]
    broken = aiusage.seal_warning(ROOT)  # Only a note: a broken review is no source, so nothing else here uses it.
    if broken:
        warnings.append(broken)

    resume_path = folder / "resume.md"
    if not resume_path.exists():
        return {"ok": False, "errors": ["resume.md is missing."], "warnings": [], "overlap": None}
    drafts: dict[str, str] = {}
    checked: dict[str, str] = {}
    for name in ("resume.md", "cover-letter.md"):
        path = folder / name
        if name == "cover-letter.md" and not path.exists():
            continue
        try:
            raw = path.read_bytes()
            drafts[name] = _decode(raw)
            checked[name] = seal.digest(raw)
        except UnicodeDecodeError:
            return {"ok": False, "errors": [f"{name} isn't saved as UTF-8 text. Save it as UTF-8 and check again."],
                    "warnings": [], "overlap": None}
        except OSError as exc:
            return {"ok": False, "errors": [f"Couldn't read {name}: {exc.strerror or exc}."], "warnings": [], "overlap": None}
    resume = drafts["resume.md"]
    blocked_terms: list[str] = []
    claimed: dict[str, list[str]] = {}
    placed: dict[str, dict[str, Any]] = {}
    # Which document each finding is about, by where it was found rather than how it's worded (r4 adversarial 2): a
    # letter's PDF that runs too long is the letter's, though its finding opens with the file's name.
    documents: dict[str, dict[str, list[str]]] = {name: {"errors": [], "warnings": []} for name in DRAFT_LABELS}
    for name, (found_errors, found_warnings) in check_drafts(drafts, cfg, sources, heading_source, company, title, posting,
                                                             source_key, source_id, terms_out=blocked_terms,
                                                             confirmed=frozenset(confirmed), claims_out=claimed,
                                                             where_out=placed, location=location, today=today,
                                                             written_from=_held_to(folder, saved, description)).items():
        errors += found_errors
        warnings += found_warnings
        documents[name]["errors"] += found_errors
        documents[name]["warnings"] += found_warnings
    # Which of the errors are title, role and win findings, which a line confirmed as honest can clear (#417), so To do can
    # say when that's the way out without reading every line again (#533). Only a pointer: the verdict is the errors.
    title_role = [error for error in dict.fromkeys(error for said in claimed.values() for error in said) if error in errors]
    if not called:
        warnings += review_use_warnings({DRAFT_LABELS[name]: text for name, text in drafts.items()}, cfg)

    if not (folder / "notes.md").exists():
        warnings.append("notes.md is missing.")

    # Finish names what it builds after the candidate and the company. A document under any other name, left from
    # before either changed, is rebuilt and checked by nothing, so it isn't sealed into the pass (#316). Once sent,
    # the folder is a record, and what it holds was named when it went.
    stale = old_names(folder, cfg, company) if names and not copies else []
    # The built documents are hashed here, before their page counts are read, rather than after the verdict.
    for path in sorted(folder.iterdir()):
        if path in stale:
            if not rebuilding:
                errors.append(f"{path.name} was built under an older name, before the company's name or yours changed, "
                              "so nothing checks it now. Check again on the dashboard, or `pyrite finish`, rebuilds this "
                              f"job's documents under the new name and moves this one into {SUPERSEDED_FOLDER}/.")
        elif path.is_file() and _built(path):
            try:
                checked[path.name] = seal.digest(path.read_bytes())
            except OSError as exc:
                errors.append(f"Couldn't read {path.name}: {exc.strerror or exc}.")
            # Finish builds only from the drafts there are, so a letter built before its draft was deleted is still
            # here, saying what no check has read (#281).
            if LETTER_DOCUMENT in path.name and "cover-letter.md" not in drafts:
                errors.append(f"{path.name} was built from a cover-letter.md that isn't here any more, so the assay can't "
                              "vouch for it. Delete it, or put the letter back.")
                documents["cover-letter.md"]["errors"].append(errors[-1])

    guard = cfg["guard"]
    for pdf in [] if rebuilding else sorted(folder.glob("*.pdf")):
        if pdf in stale:
            continue
        pages = _pages(pdf)
        is_letter = "Cover_Letter" in pdf.name
        limit = guard["max_letter_pages"] if is_letter else guard["max_resume_pages"]
        if pages is None:
            warnings.append(f"Couldn't read the page count of {pdf.name}.")
        elif pages > limit:
            errors.append(f"{pdf.name} is {pages} pages; the limit is {limit}.")
            documents["cover-letter.md" if is_letter else "resume.md"]["errors"].append(errors[-1])

    if not rebuilding and not copies and (wrong := misdated(folder, resume)):
        errors.append(f"Build failed: an earlier version built these documents with the wrong dates for {' and '.join(wrong)}, "
                      "whose heading has no place. The draft is right. Check again to build them from it.")

    drafter = drafter_versions(folder)
    if not copies:
        warnings += _rebuild_advice(drafter)

    overlap = keyword_overlap(resume, description, cfg) if description else None
    report = {"ok": not errors, "errors": errors, "warnings": warnings, "overlap": overlap, "drafter": drafter,
              "documents": documents,
              # Where each number and term a finding lists stood when checked, for flagged_where (#531).
              "where": {finding: at for finding, at in placed.items() if finding in errors or finding in warnings}}
    if company.strip() or title.strip():
        report[NAMED] = [[company, title]]
    if blocked_terms:
        report["blocked_terms"] = blocked_terms
    if title_role:
        report["title_role"] = title_role
    if stale and (report["ok"] or not rebuilding):
        # Under its own key while finish rebuilds, since then they're its to put aside, not something the check found.
        # A check that fails builds nothing, so finish puts nothing aside, and the report names none (#364).
        report["superseded" if rebuilding else "old_names"] = [path.name for path in stale]
    if report["ok"]:
        # What exactly passed, so a later change to any of it shows on the dashboard.
        report["checked"] = checked
        report["checked_sources"] = checked_sources
        if saved:
            report[WRITTEN_FROM] = posting_print(saved)
    if copies:
        # What was sent is the record, so an older drafter is only a fact about it. Rebuilding would make the folder
        # differ from what the company has, which the dashboard then flags as changed after sending.
        report["sent_drafter"] = drafter_versions(folder / SENT_FOLDER)
    return report


def _rebuild_advice(drafter: dict[str, str]) -> list[str]:
    """A warning for each built document an older drafter made, saying to rebuild it."""
    return [f"{name} was built by drafter {version}; the current drafter is {DRAFTER_VERSION}. Rebuild it to get the current format."
            for name, version in drafter.items() if version != DRAFTER_VERSION]


def older_drafters(report: dict[str, Any] | None) -> list[str]:
    """The drafter versions older than the current one that built the documents on record: the sent copies once there
    are some, otherwise the folder's. Empty when the current drafter built them all, which isn't worth saying."""
    report = report or {}
    built = report["sent_drafter"] if "sent_drafter" in report else report.get("drafter") or {}
    return sorted({version for version in built.values() if version != DRAFTER_VERSION})


def as_sent(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """A check result for a job you've applied to: advice to rebuild left out, whether or not a sent copy is on record.

    The result was saved while the job was a draft, and an application made before sent copies were kept has none. Once
    the company has the documents, rebuilding would only make the folder differ from what they have. Which drafter built
    them stays, as a fact."""
    if not report:
        return report
    advice = set(_rebuild_advice(report.get("drafter") or {}))
    return {**report, "warnings": [warning for warning in report.get("warnings") or [] if warning not in advice]}


# Above this share of the posting's skill terms a resume reads as copied from it, which screeners mark down. The
# dashboard draws the same line. With only a few terms in play the share says little, so it isn't held against a draft.
OVERLAP_MAX = 85
OVERLAP_MIN_TERMS = 5
OVERLAP_TARGET = "60 to 80%"
# Warnings a rewrite can clear. The rest, such as a file from an older drafter, are for you.
POLISH_MARKERS = ("names terms not in your approved sources", "repeats terms from the posting", "uses an em dash",
                  "reads as filler", "Cover letter runs", READS_AS_ONES)
POLISH_ASK = ("The fact checker passed your draft, so it's ready to send, but it flagged these, which are worth fixing first. "
              "Fix them and change nothing else, adding no claim the fact bank doesn't support:")


def polish_requests(report: dict[str, Any], letter: bool = True) -> list[str]:
    """What's worth one more pass on a draft that passed: warnings a rewrite can clear, and too close a copy of the posting.

    The draft is ready without these. The daily run and a refresh still give it one more go, because a
    warning you'd otherwise fix by hand is cheaper to fix before you read the draft. `letter` is whether
    the run may change the cover letter; when it can't, the letter's warnings are left for you.
    """
    asks = [warning for warning in report.get("warnings", [])
            if any(marker in warning for marker in POLISH_MARKERS) and (letter or not warning.startswith("Cover letter"))]
    copied = reads_as_copied(report.get("overlap"))
    if copied:
        asks.append(f"{copied} Aim for {OVERLAP_TARGET}: keep the terms the candidate's record backs best and say the rest in plain words. "
                    f"It uses: {', '.join(report['overlap']['covered'])}.")
    return asks


# What a warning about a title or its employer says, so the daily run can tell the writer and the briefing of it, and
# keep a pass that only polishes from adding one (adv-warnings).
TITLE_WARNING_MARKERS = ("names a title your record doesn't hold", _MAY_DIFFER)


def title_warnings(report: dict[str, Any]) -> list[str]:
    """The warnings in a report about a title the record doesn't hold or an employer it may not, which don't block a
    draft but are the writer's to read: they may say you held a title you didn't."""
    return [warning for warning in report.get("warnings", []) if any(marker in warning for marker in TITLE_WARNING_MARKERS)]


# A title warning's parts, as _unsure_message and role_errors write them, each quote by repr().
_REPR = r"(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
_ASKED_TITLE = re.compile(rf"^(?P<label>.+?) names a title your record doesn't hold, (?P<title>{_REPR})")
_ASKED_PLACE = re.compile(rf"^{re.escape(_MAY_DIFFER)}: {_REPR}(?P<rest>.*)$", re.S)
_PLACE_TITLE = re.compile(rf"^ names (?P<title>{_REPR})")


def title_asked(warning: str) -> tuple[str, str]:
    """The title a title warning asks about, or "" when it's about dates alone, and the kind of document it's in,
    "resume" or "letter", or "" when it doesn't say."""
    said = _ASKED_TITLE.match(warning)
    place = None if said else _ASKED_PLACE.match(warning)
    title = said or (_PLACE_TITLE.match(place["rest"]) if place else None)
    kind = {"Resume": "resume", "Cover letter": "letter"}.get(said["label"], "") if said else ""
    return (str(ast.literal_eval(title["title"])) if title else ""), kind


def title_changes(before: dict[str, Any], after: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The title warnings the report `after` has that `before` didn't, and those it no longer has. They're compared by
    document and title, and by employer or dates, never by the sentence they quote: a pass that takes an em dash out of
    a warned sentence adds no title (#484). A title asked about once more than before is one added."""
    def about(warning: str) -> tuple[str, ...]:
        title, kind = title_asked(warning)
        place = _ASKED_PLACE.match(warning)
        if place:
            return "at", place["rest"]
        return ("title", kind, *_title_key(_title_line(title).split())) if title else ("whole", warning)

    def beyond(these: list[str], those: list[str]) -> list[str]:
        left = Counter(about(warning) for warning in those)
        extra = []
        for warning in these:
            key = about(warning)
            if left[key]:
                left[key] -= 1
            else:
                extra.append(warning)
        return extra
    was, now = title_warnings(before), title_warnings(after)
    return beyond(now, was), beyond(was, now)


def polish_kept(asks: list[str], lost: list[str]) -> str:
    """What the timeline says of a pass that cleared warnings and was kept, `lost` being the title warnings that went
    with them, which are yours to know of: the draft may say it better now, or as if you held the title (#484)."""
    where = {"resume": " in the resume", "letter": " in the cover letter", "": ""}
    named = list(dict.fromkeys(f"{title!r}{where[kind]}" if title else "a role's dates" for title, kind in map(title_asked, lost)))
    said = "Passed the assay with warnings, so one more pass cleared what it could: " + "; ".join(asks)[:400]
    if not named:
        return said
    return f"{said.rstrip('. ')}. The assay no longer asks about {' or '.join(named[:3])}, so read what the draft says now."


def reads_as_copied(overlap: dict[str, Any] | None) -> str:
    """A sentence saying the resume uses too many of the posting's skill terms, or "" when it doesn't."""
    overlap = overlap or {}
    pct, covered = overlap.get("pct"), overlap.get("covered") or []
    if pct is not None and pct > OVERLAP_MAX and overlap.get("wanted", len(covered) + len(overlap.get("missing") or [])) >= OVERLAP_MIN_TERMS:
        return f"The resume uses {pct}% of the posting's skill terms, which reads as copied from it."
    return ""
