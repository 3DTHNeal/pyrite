"""The fact checker: deterministic gates between a tailored draft and "ready to apply".

Errors block the draft. Warnings are shown on the dashboard for you to read.
The rules restate profile/facts.md: only claim what's there, keep numbers as
measured, never use anything on the do-not-use list.

The checks that know nothing about resumes are in the `assay` package beside this one. This module adds what's
particular to Pyrite: the workspace's files and [guard] rules, a resume's name line, contact line and roles, a letter's
date and requisition number, page limits, and which drafter built a document.
"""
import bisect
import functools
import itertools
import json
import re
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from assay import __version__ as ASSAY_VERSION
from assay import binding, claims, seal
from assay.factbank import source_body as _source_body
from assay.factbank import unsupported_claims, without_contact
from assay.links import link, own_links
from assay.names import JOIN, PLAIN_NAME, confidential, flexible, respelled, term_pattern, widen
from assay.names import unguarded_terms as _unguarded_terms
from assay.numbers import NOT_MEASURED, NUMBER, number_errors
from assay.terms import CALENDAR_WORDS, WORD, borrowed_terms, known_term, novel_terms, vocabulary
from assay.text import BLANK, COMMENT, PLACEHOLDER, disguises, matchable, set_aside

from . import confirmed as confirmations
from .store import ROOT, SENT_BUILD, SENT_FOLDER, sent_copies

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
# passed by an older checker shows as changed until it's checked again. 2 checks titles and the company applied to,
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
CHECKS_VERSION = "11"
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
# In a draft a title is a claim unless the line plainly gives it to someone else (#318, _others below). "Your Staff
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
# Words before "to" that give the title after it to someone else: "reported to VP of Engineering", "deputy to the CTO".
TOWARD_OTHERS = {"reported", "reporting", "report", "reports", "presented", "presenting", "present", "pitched",
                 "escalated", "answered", "answering", "spoke", "speaking", "talked", "talking", "wrote", "writing",
                 "sent", "delivered", "demoed", "demonstrated", "introduced", "recommended", "explained", "proposed",
                 "accountable", "adviser", "advisor", "deputy", "assistant", "directly", "submitted", "handed",
                 "mentioned", "described", "showed", "shown", "sold", "gave", "given", "suggested", "listened"}
# Words before a title that give it to someone else: "worked with VP of Engineering Lin", "mentored by Distinguished
# Engineer Lin". "To", "for", "from" and "of" are read on their own, in _others.
BESIDE_OTHERS = {"with", "alongside", "beside", "by", "under", "behind", "about", "toward", "towards", "via", "against",
                 "per", "between"}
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


def _unconfirmed(text: str, confirmed: frozenset[str]) -> str:
    """A draft as written with each line you confirmed as honest blanked, for the checks a confirmation covers: titles
    and roles. Notes come out first, as they do when it prints, so a line split by one is read whole."""
    if not confirmed:
        return text
    return "\n".join(UNCONFIRMED if confirmations.key(row) in confirmed else row for row in COMMENT.sub("", text).split("\n"))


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
            if not any(pattern.search(text) for pattern in patterns for text in (line, f"50% {line} 50%")):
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
    path = ROOT / rel
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeError):
        return ""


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
    return ([(flexible(pattern), "") for pattern in cfg.get("guard", {}).get("forbidden", [])]
            + [(listed_name(term) if PLAIN_NAME.fullmatch(term) else widen(pattern), rel)
               for term, pattern, rel in listed_terms(cfg, read)[0]])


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
    word of its own, so "night jar" is Nightjar while "her on" isn't Heron (#464)."""
    lower = term.lower()
    body = respelled(term[0], True) + "".join(
        (JOIN if lower[:at] not in SPLIT_WORDS and lower[at:] not in SPLIT_WORDS else TIGHT_JOIN) + respelled(letter, False)
        for at, letter in enumerate(term[1:], start=1))
    return rf"\b{body}{'s?' if term[-1].isalpha() and term[-1].lower() != 's' else ''}\b"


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


def _sealed_sources(cfg: dict[str, Any], confirmed: set[str] | None = None) -> tuple[str, str | None, dict[str, str]]:
    """The approved sources' text, the heading source's text (None when it's missing), and a hash of the very bytes
    each was read from, keyed as source_fingerprints() keys them. One read of each file serves all three, so a source
    saved while a check runs can't be recorded as the version the draft was judged against. `confirmed`, when given,
    gains the lines the fact bank confirms, from that same read."""
    guard = cfg["guard"]
    raw: dict[str, bytes | None] = {}
    for rel in dict.fromkeys([*guard["approved_sources"], guard["heading_source"]]):
        path = ROOT / rel
        raw[rel] = path.read_bytes() if path.exists() else None
    parts = [source_body(rel, _decode(data)) for rel in guard["approved_sources"] if (data := raw[rel]) is not None]
    heading = raw[guard["heading_source"]]
    prints = {rel: seal.digest(data) if data is not None else "missing" for rel, data in raw.items()}
    prints[GUARD_KEY] = seal.value_digest(guard)
    prints[CHECKER_KEY] = CHECKER_VERSION
    if confirmed is not None:
        facts = raw.get(FACTS_FILE)
        confirmed.update(confirmed_lines(cfg, _decode(facts) if facts is not None else ""))
    record = confirmations.without(_decode(heading)) if heading is not None else None
    return "\n".join(parts), record, prints


def saved_posting(folder: Path) -> str:
    """The posting text from a folder's posting.md, without the header `pyrite folder` puts on it."""
    path = folder / "posting.md"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").partition("- **Saved:**")[2].partition("\n")[2].strip()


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


def _novel_terms(text: str, vocab: set[str], allowed: set[str]) -> list[str]:
    """Capitalized terms that no approved source has ever used: likely invented skills."""
    return novel_terms(text, vocab | allowed | ORDINARY_CAPS, TITLE_WORDS)


def known_terms(cfg: dict[str, Any]) -> set[str]:
    """The lowercase words a resume may use capitalized: the approved sources' and the ordinary ones."""
    return vocabulary(_read_sources(cfg)) | {w.lower() for w in cfg["guard"].get("ordinary_words", [])} | ORDINARY_CAPS


def still_blocked(term: str, known: set[str]) -> bool:
    """Whether a term a resume was blocked for would still be blocked, given known_terms()."""
    return not known_term(term.lower().strip("+"), known)


def _borrowed_terms(text: str, posting: str, vocab: set[str], allowed: set[str], already: list[str]) -> list[str]:
    """Posting terms the draft uses capitalized, where the capitals check alone can't tell a name from a verb."""
    return borrowed_terms(text, posting, vocab | allowed | ORDINARY_CAPS, already)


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


def disclaimer_patterns(guard: dict[str, Any]) -> list[str]:
    """The words under [guard] that open a denial, each written with a straight apostrophe also given with a curly one,
    since Word, Google Docs and a pasted letter write "haven’t" for "haven't" (#408)."""
    written = list(guard.get("disclaimers", []))
    return written + [curly for curly in dict.fromkeys(p.replace("'", "’") for p in written if "'" in p) if curly not in written]


def explain(sentence: str, guard: dict[str, Any]) -> dict[str, Any]:
    """How the confidential and unsupported checks read one piece of text, for the Profile tab's test box. See
    `assay.claims.explain`: a sentence that passes there passes in a draft."""
    patterns = disclaimer_patterns(guard)
    seen = claims.explain(sentence, guard.get("forbidden", []), guard.get("unsupported", []), patterns)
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
# do", "Many candidates don't have X. I do.", "I never had X before, but now I do" (#423). And "I don't" after others
# who lack it: "Others lack X; I don't." It reads on into the next sentence.
ECHOED = re.compile(r"[^.!?\n]{0,80}?(?:[,;:—–]\s*|[.!?]\s+|\s)(?:(?:but|and|yet|while|whereas|though|although)\s+)?"
                    r"(?:(?:now|today|already|still|certainly|definitely|actually)\s+)?(?:I|we)\s+"
                    r"(?:(?:certainly|definitely|really|now|already|still|actually)\s+)?"
                    r"(?:(do|did|does|have|had|am|was)|(don['’]t|do\s+not|didn['’]t|did\s+not))"
                    r"(?:\s+(?:now|too|also|today|already|as\s+well))?\s*(?:[.!;)]|,(?!\s*(?:however|though|but|on\s+the\s+other|in\s+fact))|$)",
                    re.I)
# A negative that's a lack, which "I don't" takes back: "Others lack X; I don't."
LACKS = re.compile(r"\b(?:lack(?:s|ed|ing)?|miss(?:es|ed|ing)?|without)\b", re.I)
# Where the clause after a denied claim ends: a question, as "Who hasn't X?" or "Isn't X what I did every week?", asks
# the reader to agree (#398).
QUESTION_END = re.compile(r"[.!?](?=\s|$)")
# Where a sentence starts: after a full stop, a question or exclamation mark, or a line break.
SENTENCE_BREAK = re.compile(r"[.!?]\s|\n")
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
    opening = list(SENTENCE_BREAK.finditer(before))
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
    rest = SENTENCE_BREAK.split(after)[0]
    negated = _negatives(clause, disclaimers)
    if negated and (NEGATED_AFTER.search(rest) or DOUBT_AFTER.search(rest) or BESTED_ME.search(rest)):
        return "twice"
    if negated and re.search(r"\b(?:my|our)\s+(?:[\w-]+\s+)?$", clause[-40:]) and TAKEN_LIGHTLY.search(rest):
        return "mine"
    echo = ECHOED.match(line_after) if negated else None
    if echo and (echo.group(1) or LACKS.search(clause)):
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
        for match in (m for pattern in patterns for m in re.finditer(pattern, sentence, re.I)):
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
                       "failed to\", \"none that weren't\", \"never had trouble\" or \"haven't forgotten\", and two negatives "
                       "affirm it. Deny it with one plain negative, as in \"I have not ...\", or leave it out.")
        elif why == "mine":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. \"My\" after a negative, as in \"I wouldn't "
                       "trade my ...\", \"I don't take my ... lightly\" or \"without my ...\", says it's yours. Deny it with "
                       "one plain negative, as in \"I have not ...\", or leave it out.")
        elif why == "echo":
            message = (f"{label} makes an unsupported claim: {line[:140]!r}. A negative taken back, as in \"Not everyone "
                       "has ..., but I do\" or \"Others lack ...; I don't\", says you have it. Deny it with one plain "
                       "negative, as in \"I have not ...\", or leave it out.")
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
        if compiled.search(span):
            matching.append(compiled)
    return "\n".join(line for line in lines if any(p.search(text) for p in matching for text in (line, f"50% {line} 50%")))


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


def check_text(
    text: str, kind: str, cfg: dict[str, Any], sources: str, company: str = "", title: str = "", contact_line: str | None = None,
    posting: str = "", blocked: list[tuple[str, str]] | None = None, requisition: list[str] | None = None,
    record: str | None = None, facts: str | None = None, terms_out: list[str] | None = None,
    confirmed: frozenset[str] | None = None, claims_out: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Check one document's Markdown. kind is 'resume', 'letter' or 'answer', an answer to an application's own
    question, which has no name or contact line and may name the company and the posting's terms as a letter may, but
    is blocked, as a resume is, for a term neither your sources nor the posting use. posting is the job's text, when there is one.
    blocked is what blocked_patterns() gives, for sources that aren't saved yet; by default it's read from the files.
    requisition is the job's own requisition numbers, from requisitions(), which a letter may cite. record is the
    heading source's text, whose titles count as held even when it isn't an approved source. facts is the fact bank's
    own text, ids and all, for binding each number to the fact it cites; by default it's read from the workspace.
    terms_out, when given, gains each term a resume is blocked for as not in the sources, for the blocked words inbox.
    confirmed is the lines you confirmed as honest, as confirmed_lines() gives them and by default read from the
    workspace: a line that reads the same skips the title and role checks, and no other (#417). Its numbers, terms and
    citations, and "Do not use" and "Unsupported", are checked as on any line.
    claims_out, when given, gains each title and role finding, the ones a confirmation can cover."""
    errors, warnings = [], []
    confirmed = confirmed_lines(cfg) if confirmed is None else confirmed
    cited_text = matchable(text)
    # The rows that hold a line you confirmed, read as written rather than as the checks read it, so a line folded to
    # look like it, such as 3⁷ for 37, isn't it. Notes come out first, so each row is the same row in every text below.
    marked = {i for i, row in enumerate(COMMENT.sub("", text).split("\n")) if confirmations.key(row) in confirmed} if confirmed else set()
    text = printed(text)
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
    text, sources, company, title, posting = (matchable(part) for part in (text, sources, company, title, posting))
    company, title = _as_name(company, NAME_WORDS["company"]), _as_name(title, NAME_WORDS["title"])
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    # Nothing from the do-not-use list, anywhere.
    for pattern, where in blocked:
        match = re.search(pattern, text, re.I)
        if match:
            errors.append(confidential(label, match, where))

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
    # And the lines you confirmed as honest, from the title and role checks, each left as a blank row (#417). Nothing
    # else reads this: every other check reads the body.
    claimed_text = "\n".join(UNCONFIRMED if i in marked else row for i, row in enumerate(text.split("\n")))
    claimed = "\n".join(line for line in claimed_text.splitlines() if line.strip() not in exempt)
    # The role is the one thing that's meant to change. The company is too, but only where a letter greets and closes:
    # named anywhere else it can read as experience ("Built data pipelines on Acme"), so a resume names it only as the
    # sources do, and a letter is warned.
    body = _set_aside_title(body, title, kind)
    if kind == "letter":
        warnings += _company_in_body(body, company, label, vocabulary(sources), sources)
    elif kind == "resume" and company.strip() and not _company_named(company, vocabulary(sources)).search(sources):
        named = _company_named(company, vocabulary(sources)).search(body)
        if named:
            errors.append(f"{label} names {named.group(0)!r}, the company you're applying to. A resume names it only "
                          "where your sources do, since anywhere else it reads as your own experience there.")
    # Judged above, so its words aren't named again as terms, and a company called 3M isn't a number.
    body = set_aside(body, company)
    if kind == "letter":
        # Only a letter is dated. A date alone on a line of a resume is a claim, and its numbers are checked.
        body = DATE_LINE.sub(" ", body)
        # A letter may cite the job's requisition number, as an application form asks. It measures nothing, and only a
        # letter needs it: on a resume it would be a claim.
        body = _set_aside_requisitions(body, requisition or [])
    # A confidential term or a disclaimed claim has been dealt with above, so its own words aren't judged again.
    for pattern, _where in blocked:
        body = re.sub(pattern, " ", body, flags=re.I)
    for span in disclaimed:
        body = body.replace(span, " ")

    own = own_links(sources)
    for line in lines:
        if line in exempt:
            continue
        if link(line, own):
            errors.append(f"{label} contains a link or domain that isn't yours: {line[:120]!r}")
        placeholder = PLACEHOLDER.search(line)
        if placeholder:
            errors.append(f"{label} has an unfilled placeholder: {placeholder.group(0)!r}")

    held_by = sources if record is None else f"{sources}\n{matchable(confirmations.without(record))}"
    titles_found = title_errors(claimed, held_by, guard, label, kind, title) + experience_title_errors(claimed, held_by, label)
    errors += titles_found
    if claims_out is not None:
        claims_out += titles_found

    def set_aside_text(sentence: str, denials: bool = True) -> str:
        sentence = set_aside(_set_aside_title(sentence, title, kind), company)
        if kind == "letter":
            sentence = _set_aside_requisitions(DATE_LINE.sub(" ", sentence), requisition or [])
        if not denials:
            # A denial's own numbers, read as the body's are: a confidential term is reported above.
            for pattern, _where in blocked:
                sentence = re.sub(pattern, " ", sentence, flags=re.I)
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
    errors += binding_errors(cited_text, label,
                             fact_bank(cfg) if facts is None else confirmations.without(facts), contact_line, set_aside_text)

    # Numbers stay as measured. Your phone number and zip code measure nothing.
    vocab = vocabulary(sources)
    # A fiscal year is a year, "FY2018" as "fiscal 2018", in the draft and in the sources, so its digits are read as a
    # year's are (#402).
    errors += number_errors(label, FISCAL_YEAR.sub(_fiscal, body), without_contact(FISCAL_YEAR.sub(_fiscal, sources)),
                            "not in the fact bank")
    errors += denial_errors(label, denied, guard["unsupported"], unsupported_text(cfg, facts))

    # Specialist terms need a source. A resume can't name a skill you've never claimed, and a title
    # from a job board is no source: on a resume only the exact title was set aside above. A letter
    # names the role in its own words, and its terms only ever warn.
    # A placeholder is reported above, so "[X]" isn't named again as a term. One line at a time, as above, so a
    # bracket left open on one line and closed on a later one can't hide the words between from this check.
    # A number is judged above with its scale, so the K of 1.4K isn't read again as a term of its own.
    plain = "\n".join(_clean_markup(NUMBER.sub(" ", PLACEHOLDER.sub(" ", row)).strip()) for row in body.splitlines())
    allowed = vocabulary("" if kind == "resume" else f"{company} {title}")
    allowed |= {w.lower() for w in guard.get("ordinary_words", [])}
    fix = ". Remove them, or add them to profile/approved-terms.txt if they're true."
    novel = _novel_terms(plain, vocab, allowed)
    if novel:
        message = f"{label} names terms not in your approved sources: {', '.join(novel[:15])}"
        if kind in ("resume", "answer"):
            errors.append(message + fix)
        else:
            warnings.append(message)
    borrowed = _borrowed_terms(plain, posting, vocab, allowed, novel) if posting else []
    if terms_out is not None and kind == "resume":
        terms_out += [term for term in [*novel, *borrowed] if term not in terms_out]
    if borrowed:
        message = f"{label} repeats terms from the posting that aren't in your approved sources: {', '.join(borrowed[:15])}"
        # An answer is typed into the form as it is, so a term only the posting uses is a claim, as on a resume.
        if kind in ("resume", "answer"):
            errors.append(message + fix)
        else:
            warnings.append(message)
    warnings += wording_warnings(body, kind, label)
    if kind == "answer":
        # An answer is pasted into the employer's form, so the roles it gives are held to the record as a letter's (#325).
        roles_found = prose_role_errors(claimed, cfg, record, company, title, sources)
        errors += roles_found
        if claims_out is not None:
            claims_out += roles_found
    return errors, warnings


def _set_aside_title(text: str, title: str, kind: str) -> str:
    """Text with the job's own title blanked out where a draft may name it: anywhere in a letter or an answer, and only
    on a resume's headline, as what it's applying for. In a resume's bullets its words are claims like any other (#286)."""
    if kind != "resume":
        return set_aside(text, title)
    return "\n".join(set_aside(row, title) if row.strip().startswith("= ") else row for row in text.split("\n"))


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


def _clause(before: list[str]) -> list[str]:
    """The last words before a title back to the start of its clause, at most CLAUSE_WORDS of them, lowercase and
    without punctuation."""
    tokens = _clause_tokens(before)
    return [_bare(word) for word in (tokens if tokens is not None else before[-CLAUSE_WORDS:]) if _bare(word)]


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
        # A negative, "no longer" or "less than" before it leaves _denied to say whether it's denied: "not a director"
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
        if (not _ends_phrase(raw[end - 1]) and end < count and _bare(raw[end]) in COMPOUND_FOLLOWERS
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
        if (_bare(text[end:end + 40].split()[0] if text[end:end + 40].split() else "") in COMPOUND_FOLLOWERS
                and not _bare(title[-1][0]).endswith("'s")):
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
        if (following and not _ends_phrase(title[-1][0]) and _bare(following[0]) in COMPOUND_FOLLOWERS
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
# Nouns before "of" that give the title after it to someone else: "deputy of the CTO", "on behalf of the VP".
OF_OTHERS = {"deputy", "assistant", "adviser", "advisor", "staff", "office", "approval", "feedback", "support",
             "sponsorship", "direction", "guidance", "leadership", "request", "behalf", "attention", "praise",
             "recognition", "endorsement", "blessing", "sign-off"}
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
# Words that can open a clause before a title or "the" in front of it without saying whose it is: "Later, the VP".
LEAD_ADVERBS = {"later", "then", "eventually", "soon", "also", "subsequently", "meanwhile", "finally", "first",
                "once", "initially", "afterwards", "afterward", "next", "that", "this", "in", "year", "month"}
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
MODALS = {"can", "could", "will", "would", "may", "might", "should", "must", "shall"}
# -ed words after a title that leave it the candidate's: "The VP of Engineering named in 2020".
SELF_VERBS = {"being", "becoming", "remaining", "staying", "serving", "acting", "working", "named", "appointed",
              "elected", "titled", "designated", "remained", "stayed", "credited", "listed", "known", "promoted",
              "hired", "recruited", "selected", "chosen", "tapped", "picked", "considered", "nominated", "offered",
              "slated", "confirmed"}
IRREGULAR_VERBS = {"built", "wrote", "led", "ran", "met", "told", "gave", "sent", "took", "brought", "taught", "found",
                   "kept", "left", "saw", "heard", "won", "chose", "drove", "hire", "hires", "support", "supports",
                   "replace", "replaces", "advise", "advises", "help", "helps", "coach", "coaches", "mentor", "mentors"}


def _others(before: list[str], after: str = "", plural: bool = False, possessive: bool = False,
            own: frozenset[str] = frozenset()) -> bool:
    """Whether a draft gives the title after these words to someone else, given what follows it on its line: "your Staff
    Engineers", "reported to the VP", "worked with the VP", "worked with the billing operations manager", "hired 4 Test
    Engineers", "The VP of Engineering approved the plan", "My manager, the VP of Engineering, asked me", "the operations
    manager's report". `possessive` says the title owns what follows it, and `own` holds the words of names that are no
    one else's: the candidate's and the employers'. Anything this can't place is a claim (#318, #368, #376)."""
    tokens = _clause_tokens(before)
    tokens = tokens if tokens is not None else [word for word in before[-CLAUSE_WORDS:] if _bare(word)]
    # Words that describe the title, after the word that opens its phrase, are read as part of it: "with the billing
    # operations manager" is "with the operations manager" (#376). The reader's title is said right after "your": "your
    # former VP", "your next VP" and "not your typical VP" are the candidate's.
    described = _described([_bare(word) for word in tokens])
    if described and _bare(tokens[len(tokens) - described - 1]) == "your":
        return False
    tokens = tokens[:len(tokens) - described]
    words = [_bare(word) for word in tokens]
    set_off = _set_off(tokens, after, own)
    marked = _marked_off(before, after) if set_off is None else None
    if marked is not None:
        set_off = _set_off(*marked, own)
    if set_off is not None:
        return set_off
    if _in_group(tokens) and not SELF_MARKED.match(after):
        return True  # Not "the leadership team, including the VP of Engineering (me)".
    if possessive:
        # "Rebuilt the operations manager's report" names whose it is, unless what's theirs is the role itself, or the
        # line takes it over or holds it: "the VP's duties", "filled the VP's shoes", "took over the VP's team", "served
        # as Senior Principal Firmware Engineer's lead" (#376).
        following = [_bare(word) for word in after.split()[:1]]
        reader = bool(words) and words[-1] == "your" and not any(
            word in TAKES | HOLDS | MOVES | CLAIM_VERBS for word in words) and following[:1] in (["post"], ["posts"],
                                                                                           ["office"])
        if following and following[0] in ROLE_WORDS | TAKEN_PLACES and not reader:
            return False  # Not "your VP of Engineering's post on fleet testing", the reader's (#397).
        prev = words[-2] if len(words) > 1 and words[-1] in DETERMINERS else words[-1] if words else ""
        if prev in CLAIM_CUES or prev in ("into", "former", "ex", "joined"):
            return False
        return not any(word in TAKES for word in words)
    if words and (words[-1].endswith("'s") or _possessive(tokens[-1])):
        # "Lin's manager", "the firmware team's director", "other teams' managers": whose it is is said, as "their"
        # says it.
        k = len(words) - 1
        while k > max(len(words) - 5, 0) and (_describes(words[k - 1]) or words[k - 1] in QUANTITIES):
            k -= 1
        if k and words[k - 1] in DETERMINERS:
            k -= 1
        words, tokens = [*words[:k], "their"], [*tokens[:k], "their"]
    following = [_bare(word) for word in after.split()[:1]]
    role = bool(following) and following[0] in ROLE_WORDS
    if words and words[-1] == "your":
        # The reader's, unless the line says the candidate is it: "I was your VP", "I am not your typical people
        # manager", "as your Staff Engineer" (#376).
        return plural or not (len(words) > 1 and (words[-2] in CLAIM_CUES or words[-2] in NOT_HELD
                                                  or words[-2].endswith("n't")))
    # A count says which as "the" does: "hired 1 Director of Firmware", "we were 2 Staff Engineers".
    determiner = words[-1] if words and (words[-1] in DETERMINERS or _counts(words[-1])) else None
    rest = words[:-1] if determiner else list(words)
    # In a list, a title is read as the list's first item is: "hired a lead, a designer and a director", "worked with
    # the firmware and test engineers".
    k, listed, clause = len(rest), False, False
    while k and (rest[k - 1] in DETERMINERS or rest[k - 1] in ("and", "or", "&") or _describes(rest[k - 1])
                 or _counts(rest[k - 1])):
        listed = listed or rest[k - 1] in ("and", "or", "&") or tokens[k - 1].endswith(",")
        clause = clause or (rest[k - 1] == "and" and k > 1 and tokens[k - 2].endswith(","))
        k -= 1
    if clause and determiner and not role:
        # "..., and the billing operations manager and I wrote the checks": "and" after a comma opening a clause of its
        # own, which the title opens. "..., and the VP of Engineering was me" says it's the candidate's (#418).
        if _does_something(after, own, plural) and not _taken_over(after):
            return True
        if _said_to_be_self(after):
            return False
    if listed:
        rest = rest[:k]
    opening = list(rest)
    while opening and (opening[0] in LEAD_ADVERBS or opening[0] in SUBORDINATORS or _date_word(opening[0])):
        opening.pop(0)
    if not opening:
        # Opening its clause: "The VP of Engineering approved the plan", "Later, the VP of Engineering asked me to lead
        # ...", "Test engineers ran the bench", "After the Director of Data Platform left, ...", "The finance analysts and
        # the billing operations manager use my mart" (#418). Without "the", or with nothing said of it, it's the
        # candidate's: "The VP of Engineering for 3 robot launches", "Then the VP of Engineering, led ...", and so is one
        # its holder left that the candidate took: "When the Director of Data Platform left, I took the role" (#418).
        return (not role and bool(determiner or plural) and _does_something(after, own, plural or listed)
                and not _taken_over(after))
    prev, earlier = rest[-1], rest[:-1]
    if prev in ("both", "all") and earlier and earlier[-1] in SUBJECT_CUES:
        prev, earlier = earlier[-1], earlier[:-1]  # "Dana Lee and Sam Ortiz were both directors" (#397)
    if (prev in ("that", "which", "who", "whom") and (determiner or plural) and not role
            and not any(word in TAKES for word in earlier) and earlier and earlier[-1] not in ROLE_WORDS | TAKEN_ROLES):
        # "the models that 35 finance analysts use", "the plan that the VP of Engineering approved": the subject of a
        # clause of its own, as a title opening the line is. Not "took the job that the VP of Engineering left" (#397).
        return _does_something(after, own, plural)
    if prev == "as" and earlier and earlier[-1] in WORKED_AS:
        # "My mother worked as a pharmacist": what someone else worked as (#421).
        return _subject_else(earlier[:-1], tokens[:len(earlier) - 1], own) and not _self_after(after)
    if prev in CLAIM_CUES or prev in ("into", "former", "ex", "one", "among", "amongst", "joined"):
        # "An engineer I mentored became a test lead", "a junior engineer who is now a staff engineer", "Dana Lee
        # became the VP": what someone else became, with nothing after it that says the candidate did too (#397).
        return (prev in SUBJECT_CUES and _subject_else(earlier, tokens[:len(earlier)], own)
                and not _self_after(after))
    if role:
        # "Interviewed candidates for the VP of Engineering role" names a role someone else was hired for; "assumed the
        # VP of Engineering role", "rose to the VP role" and "took responsibility for the VP duties" are claims.
        return prev == "for" and any(word in RECRUITING for word in earlier[-4:])
    if prev == "to":
        while earlier and earlier[-1] in MOVE_PARTICLES:
            earlier = earlier[:-1]
        if earlier and earlier[-1] in MOVES:
            return False  # "rose to the VP of Engineering"
        # "Reported to", "presented the bench to", "reported to the CEO, then to": a verb that gives what comes after
        # "to" to someone else, with nothing between but what it was given or whom else, not "led me to".
        k = len(earlier)
        while k and len(earlier) - k < 10 and earlier[k - 1] not in TOWARD_OTHERS and (
                earlier[k - 1] in DETERMINERS | {"to", "and", "or", "&", "then", "later", "of"} | MOVE_PARTICLES
                or _describes(earlier[k - 1]) or _counts(earlier[k - 1])):
            k -= 1
        if bool(k) and earlier[k - 1] in TOWARD_OTHERS:
            return True
        # "The robots deliver supplies to nurses and pharmacists": people something goes to, with no move, "from" or
        # "we" before that could make them what the candidate became (#418).
        pairs = set(zip(earlier, earlier[1:], strict=False))
        return plural and (_others_counted(words) or (not determiner and not any(
            word in MOVES or word in ("from", "become", "became", "becoming", "we", "us", "ourselves", "both")
            for word in earlier) and not pairs & {("and", "i"), ("i", "and"), ("and", "me"), ("and", "myself")}))
    if prev == "for":
        # "Built the bench for the VP", but not "stepped in for", "covered for" or "hired for the VP" (#368).
        return not earlier or earlier[-1] not in STAND_IN | MOVES
    if prev == "from":
        # "Took over from the VP" and "took the role from the VP" claim it; "took feedback from the VP" doesn't.
        return not any(word in TAKE_OVER - {"took"} or word in MOVES or word in ROLE_WORDS for word in earlier[-4:])
    if prev in BESIDE_OTHERS:
        return bool(determiner or earlier)
    if prev == "of":
        if earlier and earlier[-1] in OF_OTHERS:
            return True
        return plural and _others_counted(words)
    if prev in ATTRIBUTIONS or (prev in ("a", "an", "the", "all", "both", "several", "many") and earlier
                                and earlier[-1] in ATTRIBUTIONS):
        return bool(determiner) or plural or _named_after(after)
    return plural and _others_counted(words)


def _volunteered(before: list[str], phrase: str) -> bool:
    """Whether a title is what the candidate does unpaid, which no job of theirs is named by: "I volunteer as a tutor",
    "volunteered as a firefighter". One in capitals or one that leads, "volunteered as Director of Engineering" or "as a
    treasurer", is a claim all the same (#418)."""
    tokens = before[-9:]
    while tokens and _bare(tokens[-1]) in ("a", "an"):
        tokens = tokens[:-1]
    if not tokens or _bare(tokens[-1]) != "as" or not phrase.islower() or any(
            _title_word(word) in LEADING_ROLES | LICENSED_ROLES or word in RANKS for word in phrase.split()):
        return False
    # Back past where or how often, to the verb: "I volunteer weekly as a tutor", "volunteer at the library as a tutor".
    for token in reversed(tokens[:-1]):
        word = _bare(token)
        if word in VOLUNTEERED and not _ends_phrase(token):
            return True
        if _ends_phrase(token) or word in ("and", "but", "then", "or") or (
                len(word) > 4 and word.endswith("ed")) or word in FIRST_PERSON:
            return False
    return False


VOLUNTEERED = {"volunteer", "volunteers", "volunteered", "volunteering"}
# Role nouns for a post that leads others, which unpaid work claims as a title does: "volunteered as a director".
LEADING_ROLES = {"manager", "director", "lead", "head", "officer", "president", "vp", "chief", "founder", "svp", "evp",
                 "avp", "cto", "ceo", "coo", "cfo", "cio", "ciso", "cpo", "cmo", "cso", "cdo", "cro", "chairman",
                 "chairwoman", "chairperson", "chair", "dean", "principal", "treasurer", "secretary", "superintendent",
                 "supervisor", "captain", "sergeant", "lieutenant", "colonel", "admiral", "corporal", "partner",
                 "proprietor", "trustee", "governor", "matron", "foreman", "registrar", "coordinator", "owner"}
# Role nouns for a job that takes a licence or a register, which unpaid work claims as a title does: "volunteered as a
# nurse", "as a paramedic", "as a lawyer".
LICENSED_ROLES = {"nurse", "midwife", "surgeon", "paramedic", "physician", "clinician", "pharmacist", "physiotherapist",
                  "therapist", "dentist", "psychologist", "dietitian", "doctor", "gp", "veterinarian", "accountant",
                  "auditor", "actuary", "attorney", "lawyer", "solicitor", "barrister", "paralegal", "counsel", "notary",
                  "electrician", "plumber", "surveyor", "architect", "engineer", "teacher", "detective"}


def _counts(word: str) -> bool:
    """Whether a bare word is a count of people or things, not a year: "2", "two", "one"."""
    return (word.isdigit() and not re.fullmatch(_YEAR, word)) or word in NUMBER_WORDS or word == "one"


# Words that name a title as an example of the group before them: "executives such as the CFO".
EXAMPLE_MARKERS = {"including", "incl", "like", "especially", "notably", "particularly", "namely", "e.g", "eg",
                   "except", "excluding"}
# Words for a group of people, which a title named as one of them belongs to someone in it: "the leadership team,
# including the CEO", "Stakeholders like the plant manager" (#397).
PEOPLE_GROUPS = {"team", "teams", "leadership", "leaders", "executives", "execs", "stakeholders", "people", "staff",
                 "board", "panel", "committee", "management", "colleagues", "customers", "clients", "partners", "users",
                 "folks", "experts", "peers", "investors", "sponsors", "members", "attendees", "speakers", "audience",
                 "officers", "everyone", "others", "group", "department", "organization", "company", "suite",
                 "coworkers", "co-workers", "teammates", "mentors", "contacts", "references", "referees"}


# What, right after a title, marks it as the candidate's: "(me)", ", myself,", "(my title then)" (#397).
SELF_MARKED = re.compile(r"\s*(?:[(\[,:]|[-–—])\s*(?:(?:then|now|that's|that\s+is|i\.e\.?|i\s+was|aka)\s+)?(?:me|myself|"
                         r"i|us|ourselves|my\s+(?:own\s+|former\s+|old\s+)?(?:title|role|job|position|rank))\b", re.I)


def _in_group(tokens: list[str]) -> bool:
    """Whether a title is named as one of a group of people right before it: "the leadership team, including the CEO",
    "executives such as the CFO", "Stakeholders like the plant manager", "Former colleagues, including our VP of
    Engineering". A group of roles or titles, as in "held leadership roles, such as CTO", is no group of people (#397)."""
    words = [_bare(word) for word in tokens]
    k = len(words)
    if k and words[k - 1] in DETERMINERS:
        k -= 1
    if k > 1 and words[k - 1] == "as" and words[k - 2] == "such":
        k -= 2
    elif k and words[k - 1] in EXAMPLE_MARKERS:
        k -= 1
    else:
        return False
    if not k:
        return False
    group = words[k - 1]
    return group in PEOPLE_GROUPS or (group.endswith("s") and (_plural(group) or _title_word(group) in PERSON_NOUNS))


# Words claiming a title that say what someone became or was, whoever the subject: "became", "was", "is now".
SUBJECT_CUES = {"became", "become", "becomes", "was", "were", "is", "are", "been", "remained", "remains", "stayed",
                "now", "later", "eventually", "then", "since", "soon", "finally", "still", "also", "once", "first",
                "formerly", "previously", "currently"}
# Words that may stand between the subject of such a word and it: "who is now", "has since become".
SUBJECT_FILLERS = SUBJECT_CUES | {"has", "have", "had", "got", "get", "already", "ultimately", "quickly", "recently",
                                  "subsequently", "officially", "formally", "am", "being"}


def _subject_else(words: list[str], tokens: list[str], own: frozenset[str]) -> bool:
    """Whether the words before a word claiming a title, given bare and as written, end in someone else as its subject:
    "An engineer I mentored", "a junior engineer who", "my manager", "Dana Lee", "she", not "I", "my mentor and I",
    "my role" or a word that may be no one, as "Engineer" opening a resume's line (#397)."""
    j = len(words) - 1
    while j >= 0 and words[j] in SUBJECT_FILLERS:
        j -= 1
    if j < 0:
        return False
    if words[j] in ("he", "she", "they"):
        return True
    if words[j] in ("who", "that") and j > 0:
        # Not "As the person who was ...", "I was the engineer who became ...": the candidate (#424).
        m = j - 1
        while m > 0 and j - m < 4 and (words[m - 1] in DETERMINERS or _describes(words[m - 1])):
            m -= 1
        if m > 0 and (words[m - 1] in ("as", "i'm") or (words[m - 1] in COPULAS and m > 1 and words[m - 2] in FIRST_PERSON)):
            return False
        return _person_word(words, tokens, j - 1, own)
    m = j
    while m > 0 and m > j - 2 and words[m] in ("with", "for", "under", "on", "alongside", "beside", "to", "over", "up"):
        m -= 1
    if m > 1 and words[m - 1] in ("i", "we") and words[m] not in SELF_WORDS | COPULAS | MODALS:
        return _person_word(words, tokens, m - 2, own)  # "An engineer I mentored", "the engineers I hired"
    return _person_word(words, tokens, j, own)


def _person_word(words: list[str], tokens: list[str], j: int, own: frozenset[str]) -> bool:
    """Whether the word at j names someone other than the candidate, as a subject: "an engineer", "my manager", "Dana
    Lee", "the analysts", not "Engineer" with nothing before it, "I" or an employer."""
    word = words[j]
    if word in SELF_WORDS or word in own:
        return False
    key = _title_word(word)
    if key in PEOPLE | PERSON_NOUNS or _role_noun([key], 0) or _agent_noun(key):
        if word.endswith("s") and (_plural(word) or key in PEOPLE | PERSON_NOUNS) and word not in ("boss", "ss"):
            return not (j and words[j - 1] in ("we", "us", "our"))
        m = j - 1
        while m > 0 and j - m < 4 and words[m] not in DETERMINERS and _describes(words[m]) and not _possessive(tokens[m]):
            m -= 1  # Past what describes them: "a junior engineer".
        return m >= 0 and (words[m] in DETERMINERS | {"another", "one", "this", "that", "every", "each"}
                           or _possessive(tokens[m]))
    # A name of two words or more, not the candidate's or an employer's: "Dana Lee".
    return (j > 0 and tokens[j][:1].isupper() and tokens[j - 1][:1].isupper() and words[j - 1] not in own
            and not tokens[j - 1].endswith(",") and not any(
                w in TITLE_LEADS | LEAD_ADVERBS | ORGANIZATION_WORDS or _title_word(w) in ROLE_NOUNS or _date_word(w)
                for w in (words[j - 1], word)))


def _self_after(after: str) -> bool:
    """Whether the rest of a title's sentence may give it to the candidate too: ", and so did I", "me included", "and I
    succeeded her", "the same year I did", "after me", "I did too", but not "after I left", "and I reported to her" or
    "and hired me" (#397)."""
    tokens = re.split(r"[.!?]", after, maxsplit=1)[0].split()
    words = [_bare(word) for word in tokens]
    if any(word in SELF_WORDS for word in words) and any(word in SELF_TOO for word in words):
        return True  # "and I did too", "me included", "and so did I, likewise", "both of us"
    for k, word in enumerate(words):
        if word in SELF_WORDS - FIRST_PERSON - {"we", "we've", "we're"}:
            if k and words[k - 1] in SELF_BESIDE:
                return True  # "after me", "earlier than me", "like me"
            continue  # "and hired me": what someone else did to the candidate.
        if word in SELF_WORDS:
            following = words[k + 1] if k + 1 < len(words) else ""
            if following in PRO_VERBS and (k + 2 == len(words) or re.search(r"[,;:]$", tokens[k + 1])):
                return True  # "before I did", "the same year I did", "as was I"
            if following in NOT_HELD or following.endswith("n't"):
                continue  # "which I never did", "but I didn't"
            if (k and words[k - 1] in SUBORDINATORS) or (
                    (following in OTHER_VERBS or (len(following) > 4 and following.endswith("ed")))
                    and following not in TAKES | MOVES | SELF_VERBS | {"succeeded", "replaced", "relieved", "followed"}):
                continue  # "after I left", "and I reported to her": something else the candidate did.
            return True
        if word in PRO_VERBS and k + 1 < len(words) and words[k + 1] in FIRST_PERSON and (
                k + 2 == len(words) or re.search(r"[,;:]$", tokens[k + 1])):
            return True  # "as was I", "and so did I"
    return False


# Verbs before "as" that say what someone worked as: "My mother worked as a pharmacist" (#421).
WORKED_AS = {"worked", "works", "work", "working", "served", "serves", "serving", "trained", "trains", "training",
             "qualified", "started", "began", "retrained", "practised", "practiced", "practises", "practices", "retired",
             "moonlighted", "freelanced", "temped"}
# Words that, with the candidate named in the same sentence, say a title was theirs too: "and I did too" (#397).
SELF_TOO = {"too", "likewise", "also", "both", "well", "included", "including", "either"}
# Words before "me" that say the title was the candidate's too: "after me", "earlier than me", "like me".
SELF_BESIDE = {"after", "before", "than", "like", "besides", "including", "alongside", "succeeded", "replaced",
               "relieved", "followed"}
# Words that stand for a claim already made: "the same year I did", "as was I".
PRO_VERBS = {"did", "do", "does", "was", "were", "am", "became", "become", "had", "have", "has", "got"}


# Words in -ing that say the candidate held what follows them: "by becoming the VP", "for serving as ...". The rest,
# before a title with no determiner, describe it: "with billing operations managers".
CLAIM_GERUNDS = {"being", "becoming", "making", "serving", "acting", "staying", "remaining", "earning", "getting",
                 "reaching", "taking", "assuming", "holding", "filling", "covering", "replacing", "succeeding",
                 "doubling", "turning", "playing", "landing", "winning", "joining", "rejoining", "returning", "stepping",
                 "rising", "moving", "climbing", "graduating", "progressing", "advancing", "transitioning", "switching",
                 "working", "standing", "subbing", "substituting", "deputizing", "deputising", "relieving", "inheriting",
                 "accepting", "keeping", "retaining", "continuing", "starting", "beginning", "going", "coming",
                 "growing", "gaining", "securing", "achieving", "attaining", "receiving", "obtaining"}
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


def _described(words: list[str]) -> int:
    """How many of the last words before a title describe it, after the word that opens its phrase: "billing" in "with
    the billing operations manager" or "with billing operations managers". 0 when nothing opens such a phrase, so the
    words before are read as they stand (#376)."""
    k = len(words)
    while k and len(words) - k < 4 and _inside(words[k - 1]):
        k -= 1
    if k == len(words) or not k:
        return 0
    opener = words[k - 1]
    if opener in DETERMINERS or opener.endswith(("'s", "s'")) or _counts(opener):
        return len(words) - k
    # With no determiner, only words that describe, after a word that gives the title away or denies it: "with
    # billing operations managers", "never billing operations manager". "As billing operations manager" stays a claim.
    if (opener in BESIDE_OTHERS | NOT_HELD | ATTRIBUTIONS | {"to", "for", "from", "of", "and", "or", "&", "than"}
            or opener.endswith("n't")) and all(
                _describes(word) or (word.endswith("ing") and word not in CLAIM_GERUNDS) for word in words[k:]):
        return len(words) - k
    return 0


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
# Words before a title set off by commas: "Dana Lee, then VP of Engineering, ...", "my manager, the VP ...".
APPOSITION_LEADS = DETERMINERS | {"then", "now", "formerly", "previously", "currently", "later"}
# Last words of an organization's name, which is no person: "Globex Automation, VP of Engineering, led ...".
ORGANIZATION_WORDS = {"inc", "llc", "ltd", "llp", "plc", "gmbh", "ag", "corp", "corporation", "company", "co", "group",
                      "partners", "holdings", "industries", "solutions", "systems", "technologies", "technology",
                      "labs", "laboratories", "robotics", "automation", "instruments", "software", "networks", "bank",
                      "university", "college", "institute", "foundation", "health", "hospital", "capital", "ventures",
                      "media", "studios", "games", "energy", "motors", "analytics", "dynamics", "logistics",
                      "electronics", "semiconductor", "semiconductors", "aerospace", "pharma", "pharmaceuticals",
                      "biotech", "therapeutics", "consulting", "services", "works", "enterprises", "agency",
                      "associates", "international", "global", "worldwide", "team", "department", "board"}


def _set_off(tokens: list[str], after: str, own: frozenset[str]) -> bool | None:
    """Whether a title set off by commas after a person is theirs, or None when it isn't set off so: "My manager, the VP
    of Engineering, asked me ...", "Dana Lee, then VP of Engineering, asked me ...", "I reported to Dana Lee, our VP of
    Engineering, on ...". Said of the subject, it's theirs only where what follows says what they did; a bare title
    after a name only where they did it to the candidate ("asked me"), since a name can be an employer's. Said of an
    object, it's theirs as the words before give that person someone else's. The candidate, an employer and anything
    that isn't a person, as in "My role, the VP of Engineering, ...", never take a title so (#376)."""
    words = [_bare(word) for word in tokens]
    k = len(tokens)
    lead = words[k - 1] if k and words[k - 1] in APPOSITION_LEADS else None
    if lead is not None:
        k -= 1
    if k < 1 or not tokens[k - 1].endswith(","):
        return None
    last = k - 1
    if not tokens[last][:1].isupper():
        # A word for a person, with "my", "our", "the" or a possessive opening its phrase: "My skip-level, the CTO, ...".
        if _title_word(tokens[last]) not in PERSON_NOUNS | ROLE_NOUNS and words[last - 1:last + 1] != ["skip", "level"]:
            return None
        start = last
        while start and last - start < 4 and (_describes(words[start - 1]) or words[start - 1] in ADJECTIVAL):
            start -= 1  # "My former boss" (#397)
        if not start or not (words[start - 1] in DETERMINERS or words[start - 1].endswith("'s")):
            return None
        start -= 1
        named = False
    else:
        start = last
        while (start and last - start < 2 and tokens[start - 1][:1].isupper() and not tokens[start - 1].endswith(",")
               and words[start - 1] not in TITLE_LEADS):
            start -= 1
        name = words[start:k]
        if any(word in own or word in ORGANIZATION_WORDS or word in FIRST_PERSON | PRONOUNS | TITLE_LEADS
               | LEAD_ADVERBS | DETERMINERS | {"me", "myself", "us"} or _title_word(word) in ROLE_NOUNS
               for word in name):
            return None
        named = True
    tail, comma, rest = after.partition(",")
    if not _plain((tail if comma else re.split(r"[.;:!?]", after, maxsplit=1)[0]).split()):
        return None
    prior = words[:start]
    while prior and (prior[0] in LEAD_ADVERBS | SUBORDINATORS or _date_word(prior[0])):
        prior = prior[1:]  # "When Dana Lee, the VP of Engineering, left, ..." (#397)
    if not prior:
        # The subject: theirs where what follows the title says what they did.
        if not comma or not _does_something(rest):
            return None
        if named and lead is None and not re.match(r"\s*\S+\s+(?:me|us|my|our)\b", rest, re.I):
            return None
        return not _took_over(rest, _left([_bare(word) for word in rest.split()[:2]]))
    # An object: theirs as the words before give the person someone else's: "reported to Dana Lee, then VP ...", not
    # "succeeded Dana Lee, then VP ...".
    person = " ".join(tokens[start:k])
    if named:
        return _others(tokens[:start], f" {person}", own=own)
    return _others(tokens[:start + 1], f" {' '.join(tokens[start + 1:k])}", own=own)


def _said_to_be_self(after: str) -> bool:
    """Whether what follows a title says it's the candidate's: "was me", "became my title", "is mine" (#418)."""
    words = [_bare(word) for word in re.split(r"[.;:!?]", after, maxsplit=1)[0].split()[:4]]
    return bool(words) and words[0] in COPULAS | SAID_OF_SELF and any(
        word in SELF_WORDS | {"my", "mine", "our", "ours"} for word in words[1:])


def _taken_over(after: str) -> bool:
    """Whether what follows a title says its holder left it and the candidate took it over: "left, I took the role",
    "retired in 2021, and I replaced her" (#418), ", Ana Price, left, I took the role" (#454)."""
    named = SET_OFF_NAME.match(after)
    after = after[named.end():] if named else after
    words = [_bare(word) for word in after.split()[:3]]
    while words and (words[0] in PLURAL_ADVERBS or _adverb(words[0])):
        words.pop(0)
    return bool(words) and words[0] in LEFT_VERBS and (_took_over(after, _left(words)) or bool(TOOK_TEAM.search(
        re.split(r"[.!?;]", after, maxsplit=1)[0])))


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
    until 2023" and "I was it" take it over too."""
    sentence = re.split(r"[.!?;]", rest, maxsplit=1)[0]
    if ROLE_TO_ME.search(sentence) or re.search(r"\bI(?:'m|\s+am|\s+was|\s+became|\s+had\s+become)\s+(?:\w+\s+)?(?:her|his|"
                                                r"their|the|its)\s+(?:successor|replacement)\b", sentence, re.I):
        return True  # "the role fell to me", "the role became mine", "the board gave me the job", "I was her successor"
    if left and re.search(r"\bI\s+(?:was|became|had\s+become)\s+it\s*$", sentence, re.I):
        return True  # "When Dana Lee, the VP of Engineering, left, I was it"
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
# Words that open a clause about someone named after them: "When Dana Lee, the VP of Engineering, left".
SUBORDINATORS = {"when", "after", "before", "while", "once", "since", "until", "because", "as", "if", "though",
                 "although", "whereas", "whenever"}


def _marked_off(before: list[str], after: str) -> tuple[list[str], str] | None:
    """A title set off by brackets or dashes after a person, as commas would set it off, given as the words of its
    clause before it and what follows: "My former boss (the VP of Engineering) asked me" is read as "My former boss, the
    VP of Engineering, asked me", and so is "My manager — the VP of Engineering — asked me" (#397)."""
    close = re.match(r"\)|\]|\s*[—–]|\s+-\s", after)
    if not close:
        return None
    dash = close.group(0).strip() not in (")", "]")
    tokens = before[-CLAUSE_WORDS:]
    for i in range(len(tokens) - 1, max(len(tokens) - 3, -1), -1):
        token = tokens[i]
        if dash and token in ("—", "–", "-"):
            inside = tokens[i + 1:]
        elif not dash and token[:1] in "([" and not token.endswith((")", "]")):
            inside = [token[1:]] if token[1:] else []
            inside += tokens[i + 1:]
        else:
            continue
        if not i or len(inside) > 1 or re.search(r"[,;:.!?]$", tokens[i - 1]):
            return None
        clause = _clause_tokens([*tokens[:i - 1], tokens[i - 1] + ",", *inside])
        return (clause, "," + after[close.end():]) if clause else None
    return None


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


def _denied(before: list[str], after: str, phrase: str = "") -> bool:
    """Whether a draft denies holding the title after these words, in one plain negative right before it, with nothing
    after it in its clause that says it was held at some other time: "Tech lead, not a people manager, for a team of
    3", "I have never been the VP of Engineering", "as software lead rather than as the director of firmware". Two
    negatives affirm it ("I was never not the VP", "I can't say I wasn't the VP"), and "not only", "not just", "no
    longer", "not ... until 2020" and the like say it was held (#376)."""
    if _disowned(after):
        return True  # "The VP of Engineering title was never mine" (#397).
    tokens = _clause_tokens(before)
    if not tokens or _bare(phrase.split()[0] if phrase else "") in HELD_ANYWAY:
        return False  # "not a bad people manager", "not the only test lead": held after all.
    # Nothing else may stand between: "not the first VP", "not your typical VP" and "not the best VP" say it was held.
    words = [_bare(word) for word in tokens]
    k = _denied_through(words)
    if not k:
        return False
    negative = words[k - 1]
    # Negatives are counted in the title's own clause, so "I have never been a people manager, and I have never been a
    # director" denies each, and so does "No, I wasn't a director" (#419).
    clause = re.split(r",\s+(?:and|but|so|yet|or|nor|while|whereas|though|although)\s+", " ".join(tokens))[-1]
    clause = re.sub(r"^\s*no\s*,\s*", "", clause, flags=re.I)
    if negative == "than":
        if k < 2 or words[k - 2] != "rather" or _negatives(clause, []):
            return False
    elif not (negative in NOT_HELD or negative.endswith("n't")) or _negatives(clause, []) != 1:
        return False
    # "Yet" said of the past says it was held later: "I was not yet a director in 2020", "I hadn't yet been a director",
    # "I wasn't a director yet". Said of now, it denies: "I'm not a director yet", "I haven't yet been a director" (#419).
    if ("yet" in words[k:] or re.match(r"\s*yet\b", after, re.I)) and any(
            word in PAST_TENSE for word in words[max(k - 3, 0):k]):
        return False
    return not _held_after_all(after, phrase)


# Verbs of the past, which with "yet" say a title denied then was held later (#419).
PAST_TENSE = {"was", "were", "wasn't", "weren't", "had", "hadn't", "did", "didn't"}


def _denied_through(words: list[str]) -> int:
    """Where the words a negative may stand before, back from a title, begin: "was never the", "never held the title of",
    "don't hold the rank of" (#397)."""
    k = len(words)
    while k:
        if words[k - 1] in DENIED_THROUGH:
            k -= 1
        elif k > 1 and words[k - 1] == "of" and words[k - 2] in TITLE_NOUNS:
            k -= 2
        else:
            break
    return k


# "The VP of Engineering title was never mine", "role was not mine", "title was never held by me": a title said after it
# not to have been the candidate's, to the end of its clause (#397).
DISOWNED = re.compile(r"\s+(?:title|role|position|rank|job)\s+(?:was|is|has\s+been|had\s+been)\s+(?:never|not)\s+"
                      r"(?:mine|me|held\s+by\s+me|my\s+(?:own\s+)?(?:title|role|position|rank|job))\s*(?:$|[.;:!?,])", re.I)


def _disowned(after: str) -> bool:
    return bool(DISOWNED.match(after))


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


def _held_after_all(after: str, phrase: str = "") -> bool:
    """Whether what follows a denied title in its clause says it was held after all, at another time, or its sentence
    goes on to say so after "but" or "though": "but I held the role", "but at Globex Automation", "but here". One that
    names another title held instead, as "but later a software lead" does, leaves the denial standing: that title is
    read on its own (#399)."""
    clause = re.split(r"[,;:.!?()\[\]—–]|\s[-‐‑]\s|\b(?:but|though|although|whereas)\b", after, maxsplit=1)[0]
    if any(_bare(word) in HELD_AFTER_ALL for word in clause.split()):
        return True
    contrast = re.search(r"\b(?:but|yet|though|although|however|instead)\b(.*)", re.split(r"[.!?]", after, maxsplit=1)[0],
                         re.I)
    if contrast is None or _names_another(contrast.group(1), _title_key(_title_line(phrase).split()) if phrase else ()):
        return False
    return bool(HELD_INSTEAD.search(contrast.group(1)) or HELD_ELSEWHERE.match(contrast.group(1)))


def _names_another(text: str, key: tuple[str, ...]) -> bool:
    """Whether the words after a denied title's "but" say the candidate held another title instead, not the one denied
    or one with words left out of it: "but later a software lead", "but at Lakeshore Instruments I was an embedded
    software engineer", "but I held the role of software lead", "but I became a firmware engineering manager", not "but
    I held the VP role", "alongside the CTO" or "with a team of engineers" (#399)."""
    tokens = _title_line(text).split()
    words = [_bare(token) for token in tokens]
    for i, token in enumerate(tokens):
        if not _role_word(token) or _plural(token):
            continue
        k = i
        while k > 0 and i - k < 4 and words[k - 1] not in DETERMINERS and _describes(words[k - 1]):
            k -= 1
        cue = words[k - 1] if k else ""
        if cue in ("a", "an", "the", "my"):
            cue = words[k - 2] if k > 1 else ""
            held = not cue or cue in INSTEAD_HELD | HOLDS | {"did", "filled", "kept", "occupied"}
        else:
            held = cue in INSTEAD_HELD or (cue == "of" and k > 1 and words[k - 2] in ROLE_WORDS | TITLE_NOUNS) or (
                cue in ("to", "into") and k > 1 and words[k - 2] in MOVES | MOVE_PARTICLES)
        if held and not (key and _held(_title_key(tokens[k:i + 1]), {key})):
            return True
    return False


# Words right before another title, after a denied one's "but", that say it was held instead (#399).
INSTEAD_HELD = SINGLE_CUES | INSTEAD | {"later", "then", "now", "eventually", "soon", "afterwards", "finally",
                                        "ultimately", "subsequently", "is", "be", "being", "becoming"}


# After a denied title and "but", words that say it was held anyway: "but I held the role", "in all but name" (#399).
HELD_INSTEAD = re.compile(
    r"\b(?:held|had|filled|performed|played|did|took|assumed|carried|occupied|kept|got)\s+(?:(?:the|that|this|its|their|"
    r"his|her)\s+(?:[\w'’-]+\s+){0,3}?)?(?:role|title|position|job|post|part|function|duties|seat|"
    r"mantle|responsibilities|it)\b|\b(?:in\s+all\s+but\s+(?:name|title)|in\s+everything\s+but\s+name|in\s+practice|"
    r"in\s+effect|de\s+facto|effectively|functionally|unofficially|informally|in\s+reality|for\s+all\s+intents|"
    r"to\s+all\s+intents|acting\s+as|acted\s+as|served\s+as|was\s+one|was\s+it)\b", re.I)
# After a denied title and "but", a place or time it was held at instead: "but at Globex Automation", "but here",
# "but I was later", "but in 2021" (#399).
HELD_ELSEWHERE = re.compile(
    rf"\s*(?:,\s*)?(?:(?:I|[Ii]t)\s+(?:was|became|did)\s+)?(?:only\s+|just\s+)?(?:at\s+(?:[A-Z]|another|a\s+different|the\s+next)|"
    rf"in\s+(?:[A-Z]|{_YEAR}|the\s+next|another|my\s+next|a\s+later)|by\s+{_YEAR}|from\s+{_YEAR}|after\s+|before\s+|"
    rf"since\b|until\b|here\b|there\b|later\b|then\b|now\b|afterwards?\b|elsewhere\b|eventually\b|soon\b|today\b)")


def _others_counted(words: list[str]) -> bool:
    """Whether a plural title is counted as other people, given the words of its clause before it, with nothing there
    that puts the candidate among them: "Hired 4 Test Engineers", "a team of 7 firmware and test engineers", not "we
    were 2 Staff Engineers" or "one of 3 Staff Engineers"."""
    k = len(words)
    floor = max(k - 5, 0)
    while k > floor and (words[k - 1] in ("and", "or", "&", "other", "more", "new") or _describes(words[k - 1])):
        k -= 1
    if not k or not (words[k - 1].isdigit() or words[k - 1] in NUMBER_WORDS | {"several", "many", "multiple",
                                                                               "numerous", "dozens"}):
        return False
    if words[k - 1].isdigit() and re.fullmatch(_YEAR, words[k - 1]):
        return False
    # "I was one of 7", "we were 7", "I and 6 other Staff Engineers" count the candidate in; "I managed 7" doesn't.
    head = words[:k - 1]
    return not any(word in JOINS_THEM or (word in FIRST_PERSON and not (j + 1 < len(head) and head[j + 1] in MANAGED))
                   for j, word in enumerate(head))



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


def _named_after(after: str) -> bool:
    """Whether a name follows a title: "Mentored Staff Engineer Lin", not "Hired VP of Engineering in 2020"."""
    following = after.split()[:1]
    return bool(following) and following[0][:1].isupper() and not _date_word(_bare(following[0])) and \
        _bare(following[0]) not in ("i", "i've", "i'd", "i'm")


def _does_something(after: str, own: frozenset[str] = frozenset(), plural: bool = False) -> bool:
    """Whether what follows a title says it did something: "approved the plan", ", Dana Lee, hired me", "asked me to lead
    3 robot launches", "and I wrote the checks", "I supported asked for a faster tool". A word that says what it is,
    "was me", "became my role", leaves it a claim, unless it names someone else, as "on the grant was Dana Lee" does
    (#403), and so does a comma with nothing named before what follows, as in "Then the VP of Engineering, led 3 robot
    launches", and a verb with no one after it that could say how the title was given: "The VP of Engineering named in
    2020" (#318, #368). After a title that names several people, any verb says what they did: "use my dashboards",
    "check them every shift" (#397). `own` holds the words of names that are no one else's, as _others reads them."""
    named = re.match(r"\s*,(?:\s+[A-Z][\w'’.-]*){1,3},\s*(.*)", after)
    rest = named.group(1) if named else after
    # ", my manager, asked me", ", the VP of Engineering, asked me": a person or a title set off by commas, with "my",
    # "our" or "the" (#376).
    person = re.match(r"\s*,\s+(?:my|our|their|his|her|the)\s+((?:[\w'’-]+\s+){0,4}[\w'’-]+),\s*(.*)", after, re.I)
    if (not named and person and _plain(person.group(1).split())
            and any(_title_word(word) in PERSON_NOUNS | ROLE_NOUNS for word in person.group(1).split())):
        rest = person.group(2)
    if re.match(r"\s*[,;:(—–-]", rest):
        return False
    tokens = re.split(r"[.;:!?]", rest, maxsplit=1)[0].split()
    if len(tokens) > 1 and _bare(tokens[0]) in ("and", "&") and _bare(tokens[1]) in SELF_WORDS:
        return True  # "The billing operations manager and I wrote the checks": someone beside the candidate (#397).
    if tokens and _bare(tokens[0]) in ("and", "or", "&"):
        # "The VP of Engineering and the Director of Product signed off": what the list did.
        plural = True
        k = 1
        while k < len(tokens) and k <= 6 and (_bare(tokens[k]) in DETERMINERS | QUANTITIES | {"of"} or _counts(
                _bare(tokens[k])) or _describes(_bare(tokens[k]))) and _bare(tokens[k]) not in OTHER_VERBS:
            k += 1
            if _role_word(tokens[k - 1]) and not (k < len(tokens) and _role_word(tokens[k])):
                break  # "Ward managers and matrons check my dashboards": to what the list did (#397).
        tokens = tokens[k:] if k > 1 else tokens
    if plural and len(tokens) > 2 and _bare(tokens[0]) in PHRASE_OPENERS:
        # "Clinicians across the trust check my dashboards", "Pharmacists in every hospital check them": past where, to
        # what they did (#418).
        k = 1
        while k < len(tokens) - 1 and (_bare(tokens[k]) in DETERMINERS | QUANTITIES or _counts(_bare(tokens[k]))):
            k += 1
        if (k + 1 < len(tokens) and not tokens[k].endswith(",") and tokens[k][:1].islower()
                and tokens[k + 1][:1].islower() and _bare(tokens[k]) not in SELF_WORDS and _plural_verb(tokens[k + 1:])):
            return True
    if tokens and _bare(tokens[0]) in PHRASE_OPENERS:
        # "The VP of Engineering at the time asked me", "The principal investigator on the grant was Dana Lee": past
        # where and when, to what it did (#397, #403).
        k = 0
        while k < len(tokens) and k < 7 and not tokens[k].endswith(",") and _bare(tokens[k]) not in (
                OTHER_VERBS | COPULAS | MODALS) and (
                _bare(tokens[k]) in PHRASE_OPENERS | DETERMINERS | {"and", "&"} or tokens[k][:1].isupper()
                or tokens[k][:1].isdigit() or _describes(_bare(tokens[k]))):
            k += 1
        if k == len(tokens) or tokens[k - 1].endswith(","):
            return False
        tokens = tokens[k:]
    if not tokens:
        return False
    if _bare(tokens[0]) in ("who", "that") and len(tokens) > 1 and _bare(tokens[1]) not in SELF_WORDS:
        tokens = tokens[1:]  # "The VP of Engineering who hired me": what they did.
    elif len(tokens) > 2 and (_bare(tokens[0]) in SELF_WORDS or (
            _bare(tokens[0]) in ("whom", "that", "who") and _bare(tokens[1]) in SELF_WORDS)):
        # "The plant manager I supported asked for a faster tool": past what the candidate did for them, to what they
        # did. "The VP of Engineering I replaced", "whom I succeeded" or "I became" take the title over (#397).
        k = 1 if _bare(tokens[0]) in SELF_WORDS else 2
        if _bare(tokens[k]) in TAKES | MOVES | COPULAS | MODALS | SELF_VERBS | {"succeeded", "replaced", "relieved"}:
            return False
        k += 1
        while k < len(tokens) and k < 7 and _bare(tokens[k]) not in OTHER_VERBS | COPULAS | MODALS and not (
                len(_bare(tokens[k])) > 4 and _bare(tokens[k]).endswith("ed")):
            k += 1
        if k == len(tokens):
            return False
        tokens = tokens[k:]
    verb = _bare(tokens[0])
    if plural and verb in COPULAS:
        # "Finance analysts are my main users", "have asked for it": what they are or did, unless it puts the candidate
        # among them or calls it a title: "were 2 of us", "were our titles" (#397).
        return not any(_bare(token) in SELF_WORDS | {"mine", "ours"} or _title_word(token) in TITLE_NOUNS
                       for token in tokens[1:])
    if verb in COPULAS and len(tokens) > 1 and verb not in ("has", "had", "have"):
        # "The principal investigator on the grant was Dana Lee", "was my mentor": someone else held it (#403).
        return _someone_else(tokens[1:], own)
    if verb in COPULAS or verb in SAID_OF_SELF or any(_bare(token) in ("myself", "as") for token in tokens[1:]):
        return False
    if verb in MODALS:
        # "My previous manager can speak to my work", "the VP of Engineering will vouch for me": what they'd do, not
        # "will be me" (#376).
        following = _bare(tokens[1]) if len(tokens) > 1 else ""
        return bool(following) and following not in COPULAS | SAID_OF_SELF | {"have", "has", "had", "not", "never"}
    if verb in SELF_VERBS:
        # "The VP of Engineering named me software lead", not "The VP of Engineering named in 2020".
        following = tokens[1] if len(tokens) > 1 else ""
        return _bare(following) in OBJECTS or (following[:1].isupper() and not _dated(_bare(following)))
    if verb in OTHER_VERBS or (len(verb) > 4 and verb.endswith("ed")):
        return True
    if plural:
        # "Finance analysts use my dashboards", "ward managers check them every shift", "rely on the mart" (#397).
        return _plural_verb(tokens)
    return False


def _plural_verb(tokens: list[str]) -> bool:
    """Whether these words, after a title that names several people, open with a verb they're the subject of, past a word
    for how often: "use my dashboards", "also check them", not "across 3 teams" or "like me" (#397)."""
    k = 0
    while k < len(tokens) - 1 and (_bare(tokens[k]) in PLURAL_ADVERBS or _adverb(_bare(tokens[k]))):
        k += 1
    verb = _bare(tokens[k])
    following = _bare(tokens[k + 1]) if k + 1 < len(tokens) else ""
    return (bool(re.fullmatch(r"[a-z]+(?:n't)?", verb)) and verb not in NOT_PLURAL_VERBS and not _date_word(verb)
            and not (verb == "like" and following in SELF_WORDS) and not _adverb(verb))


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
# Words that open a phrase of where or when after a title that opens its clause: "The VP of Engineering at the time".
PHRASE_OPENERS = {"on", "at", "for", "in", "of", "from", "over", "with", "within", "across", "during", "behind", "under",
                  "inside", "then", "back"}

# Words after a plural title that aren't a verb it's the subject of: "Staff Engineers across 3 teams", "engineers such
# as", "Staff Engineers like me".
NOT_PLURAL_VERBS = (TITLE_STOPS | DETERMINERS | PHRASE_OPENERS | {
    "and", "or", "nor", "but", "so", "yet", "as", "than", "such", "including", "especially", "notably", "except",
    "excluding", "who", "that", "which", "whom", "whose", "via", "per", "versus", "vs", "plus", "alike", "only",
    "first", "included", "inclusive", "named", "titled", "level", "levels", "role", "roles", "title", "titles",
    "position", "positions", "track", "ladder", "band", "grade", "salary", "salaries", "pay", "comp", "about", "around",
    "under", "above", "below", "beyond", "toward", "towards", "against", "among", "amongst", "between", "without",
    "within", "throughout", "into", "onto", "upon", "out", "off", "up", "down", "near"}) - {"like"}


def _someone_else(tokens: list[str], own: frozenset[str]) -> bool:
    """Whether the words after "was", in what's said of a title, name someone other than the candidate: "Dana Lee", "my
    mentor", "now my peer", "a colleague", not "me", "my title", "Alex Rivera" or "the first in the role" (#403)."""
    while len(tokens) > 1 and _bare(tokens[0]) in ("now", "then", "still", "also", "later", "eventually", "once"):
        tokens = tokens[1:]
    first = _bare(tokens[0])
    if tokens[0][:1].isupper() and first not in TITLE_LEADS | FIRST_PERSON | {"me", "myself"} and not _date_word(first):
        names = []
        for token in tokens:
            if not token[:1].isupper() or _bare(token) in TITLE_LEADS:
                break
            names.append(_bare(token).removesuffix("'s"))
            if token.endswith((",", "'s", "’s")):
                break
        return not any(name in own or _title_word(name) in ROLE_NOUNS or name in ORGANIZATION_WORDS for name in names)
    k = 1 if first in DETERMINERS else 0
    while k < len(tokens) - 1 and k < 3 and _describes(_bare(tokens[k])) and _title_word(tokens[k]) not in PERSON_NOUNS:
        k += 1
    return bool(k) and k < len(tokens) and _title_word(tokens[k]) in PERSON_NOUNS - {"member", "staff", "people"}


# Words that can follow a verb as the person or thing it's done to: "named me", "promoted the team".
OBJECTS = {"me", "us", "him", "her", "them", "it", "my", "our", "his", "their", "its", "the", "a", "an", "this", "that",
           "these", "those", "each", "every", "both", "all", "several"}


# In the sources, a title is the candidate's only where a line plainly says they held it, in one of a few ways: a role
# heading, the master resume's headline or a fact bank's role line; a line or clause the title opens and that goes on
# only with where, when or what, as a fact bank writes ("Software lead on 3 robot launches", "Acting Firmware Director
# (interim, 9 months)"); or "I", or no one, before "was", "became", "served as", "joined ... as", "promoted to",
# "stepped up to", "held the title of" or "held the ... role", or "My title was" (#283, #323, #366). Never where the
# clause denies or hedges it ("Never VP of Engineering", "Aspiring VP of Engineering", "I was not ..."), or gives it to
# anyone else ("Lin became ...", "Staff Engineer on my team built the simulator", "I was Staff Engineer Lin's mentor").
# Anything else approves nothing (#351).
# Words that name someone other than the candidate as the subject of what follows them.
PRONOUNS = {"he", "she", "they", "we", "you", "him", "them", "it", "his", "hers", "their"}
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
            or _hedged(after)):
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
    r"de\s+facto)\b", re.I)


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


def _titles_in(line: str) -> list[tuple[str, tuple[str, ...]]]:
    """The title-shaped phrases in one line that it claims, each as written and as compared. A phrase naming someone
    else's people or a thing, such as "your Staff Engineers" or "Hired 4 Test Engineers", is left out."""
    return [(phrase, key) for phrase, key, _before, _start in _title_spans(line)]


@functools.lru_cache(maxsize=16)
def _title_spans(line: str) -> tuple[tuple[str, tuple[str, ...], list[str], int], ...]:
    """_titles_in's phrases, each with the words before it on its line, as many as decide whose it is, and where it
    starts in _title_line(line). Kept for the last few lines read, since the role checks read each line's titles
    several times (#385)."""
    return tuple((phrase, key, before, start) for phrase, key, before, start, _end, _several in _claims(_Words(line)))


def _claims(words: _Words, own: frozenset[str] = frozenset()) -> list[tuple[str, tuple[str, ...], list[str], int, int, bool]]:
    """The titles a line of a draft claims, as (phrase, key, words before, start, end, whether it names several people).
    A title joined by "and" to one the line gives to someone else is theirs too: "reported to the VP of Engineering and
    the Director of Robotics". One joined by "or" or "nor" to one the line denies is denied too: "never a people manager
    or a director". `own` holds the words of names that are no one else's, as _others reads them."""
    found: list[tuple[str, tuple[str, ...], list[str], int, int, bool]] = []
    last: tuple[int, bool, bool] | None = None
    spans = [(span, words.before(span[2])) for span in _spans(words)]
    spans.sort(key=lambda item: (item[0][2], item[0][3]))
    seen: set[tuple[int, int]] = set()
    for (phrase, key, start, end, plural), before in spans:
        if (start, end) in seen:
            continue
        seen.add((start, end))
        after = words.after(end)
        denied = _denied(before, after, phrase)
        among = _among(phrase, before)
        given = denied or (not among and (_others(before, after, plural, phrase.endswith(("'s", "’s", "s'", "s’")), own)
                                          or _volunteered(before, phrase)))
        if (not given and not among and last is not None and last[1] and last[0] <= start
                and (_joined(words.text[last[0]:start], denied=last[2]) or (
                    # "never a manager, a director or a VP": a list the denial ends with "or" (#419).
                    last[2] and _joined(words.text[last[0]:start]) and re.match(r",?\s+(?:or|nor)\s", after)))
                and not (after.split()[:1] and _bare(after.split()[0]) in ROLE_WORDS)
                and not (last[2] and _held_after_all(after)) and not _said_to_be_self(after)):
            given, denied = True, last[2]
        last = (end, given, denied)
        if not given:
            found.append((phrase, key, before, start, end, plural))
    return found


def _among(phrase: str, before: list[str]) -> bool:
    """Whether a title's first word, or the words right before it, put the candidate among those it names: "worked with
    the other VPs", "the other two VPs", "my peer directors", but not "other teams' managers", whose "other" is the
    teams' (#376)."""
    if _bare(phrase.split()[0]) in PEERS:
        return True
    for word in reversed(before[-2:]):
        if _possessive(word):
            return False
        if _bare(word) in PEERS:
            return True
    return False


def _possessive(token: str) -> bool:
    """Whether a word as written owns what follows it: "Lin's", "the team's", "other teams'"."""
    return bool(re.search(r"(?:['’]s|s['’])[^\w'’]*$", token, re.I))


def _joined(gap: str, denied: bool = False) -> bool:
    """Whether the words between two titles only join them: " and the ", ", ", " or ". After a title denied, only "or"
    and "nor" do, since "not a people manager, and the VP of Engineering" says the second was held."""
    if denied:
        return bool(re.fullmatch(rf"\s*,?\s*(?:or|nor)\s+(?:{_JOINED_DETERMINER}\s+)?", gap, re.I))
    return bool(re.fullmatch(rf"\s*(?:,|,?\s*(?:and|or|&))\s+(?:{_JOINED_DETERMINER}\s+)?", gap, re.I))


# What may open the second of two joined titles: "the VP and the CTO", "the operations manager and two finance analysts"
# (#397).
_JOINED_DETERMINER = (r"(?:the|a|an|their|its|his|her|our|\d+|two|three|four|five|six|seven|eight|nine|ten|several|many|"
                      r"some|other|various|dozens\s+of)")


# Words that put the candidate among the people a sentence names: "one of 2 promoted", "2 promoted, me included".
AMONG_SELF = {"me", "myself", "us", "we", "ourselves", "among", "amongst", "including", "included", "incl", "inclusive"}
# Words that put the candidate among the people a count names: "I was one of 7 Staff Engineers", "we were 2".
JOINS_THEM = {"me", "myself", "us", "we", "ourselves", "among", "amongst", "one", "our", "was", "were", "is", "am", "are",
              "be", "been", "being", "became", "become", "becomes", "becoming", "remained", "remain", "stayed", "as",
              "named", "appointed", "elected", "made", "titled", "designated"}
# Words that stand for people, as the subject or object of a promotion: "2 of them were promoted", "several were".
PEOPLE_WORDS = {"them", "they", "others", "both", "several", "many", "most", "few", "half", "some", "whom", "who", "all"}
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
# Words between the subject of a promotion and "promoted": "2 of them were later promoted".
PROMOTION_FILLERS = {"were", "was", "got", "get", "been", "being", "have", "has", "had", "later", "then", "eventually",
                     "also", "since", "soon", "quickly", "each", "all", "both", "subsequently", "ultimately"}


def _people(word: str, alone: bool = False) -> bool:
    """Whether a word ending the subject or object of a promotion names other people: "engineers", "them", "Lin", or a
    count standing alone for them, `alone` saying nothing comes between it and the start of its clause or "and": "Hired
    4 engineers, and 2 were promoted". A year, "years", "launches" or "levels" names no one (#355)."""
    if word in PEOPLE_WORDS:
        return True
    if word.endswith("s") and not word.endswith(("ss", "'s")) and _title_word(word) in PEOPLE | ROLE_NOUNS:
        return True
    if word in ("people", "staff", "folks", "everyone"):
        return True
    if (word.isdigit() and not re.fullmatch(_YEAR, word)) or word in NUMBER_WORDS:
        return alone
    return False


def _promotes_others(before: list[str], after: str) -> bool:
    """Whether a draft gives a promotion to the title after these words to other people, and nowhere puts the candidate
    among them: "2 were promoted to Staff Engineer", "two engineers I hired were promoted to Staff Engineer", "Promoted 2
    engineers to Staff Engineer". Only a subject or object that names people counts: "In 2020 promoted", "Within 2 years
    promoted" and "Moved through 3 levels to" are the candidate's (#355). "One of 2 promoted", "2 promoted, me included"
    and "2 promoted; then I followed" are claims, and so is anything more the sentence goes on to say after the title,
    since it may be said of the candidate: "2 promoted to Staff Engineer, then joined them" (#319)."""
    floor = max(len(before) - 2 * CLAUSE_WORDS, 0)
    start = next((i + 1 for i in range(len(before) - 1, floor - 1, -1) if re.search(r"[.!?]$", before[i])), None)
    if start is None and floor:
        return False  # A sentence too long to read through is left a claim.
    raw = before[start or 0:]
    tail = re.split(r"(?<=[.!?])\s", after, maxsplit=1)[0]
    if re.search(r"[,;:(—–]|\s-\s", tail) or len(tail.split()) > 6:
        return False
    words = [_bare(word) for word in raw]
    # "I" counts the candidate in, unless it opens a clause about the people promoted: "engineers I hired".
    exempt = {i for i, word in enumerate(words) if word in ("i", "i've", "i'd") and 0 < i < len(words) - 1
              and (_people(words[i - 1], True) or words[i - 1] in ("that", "who", "whom"))
              and words[i + 1] in MANAGED}
    everything = words + [_bare(word) for word in tail.split()]
    if any(word in AMONG_SELF or (word in FIRST_PERSON and i not in exempt) for i, word in enumerate(everything)):
        return False
    pairs = list(zip(everything, everything[1:], strict=False))
    if any((word in ("one", "first", "second", "last", "each", "either") and following == "of")
           or (word == "my" and following in ("own", "promotion", "turn", "title")) for word, following in pairs):
        return False
    if words[-1:] != ["to"]:
        return False
    words = words[:-1]
    # "Was promoted, as 2 others were promoted to Staff Engineer": another promotion in the sentence may be the
    # candidate's.
    if sum(word.startswith("promot") for word in everything) > 1:
        return False
    if words[-1:] == ["promoted"]:
        subject = [i for i in range(len(words) - 1) if i not in exempt and i - 1 not in exempt and words[i]]
        while subject and words[subject[-1]] in PROMOTION_FILLERS:
            subject.pop()
        if len(subject) > 2 and words[subject[-2]] == "of" and words[subject[-1]] in ("whom", "them", "which"):
            return _people(words[subject[-3]], True)  # "2 of whom were promoted".
        while subject and words[subject[-1]] in ("that", "who", "whom"):
            subject.pop()
        if not subject:
            return False
        last = words[subject[-1]]
        # "An engineer I hired was promoted": one person named as someone else. "Firmware engineer promoted to" is the
        # candidate, as a resume line leaves them out.
        if last in PEOPLE and (bool(exempt) or any(words[i] in ("a", "an", "another", "one", "the") for i in subject[-3:-1])):
            return True
        alone = len(subject) == 1 or words[subject[-2]] in ("and", "but", "while") or bool(
            re.search(r"[,;:]$", raw[subject[-2]]))
        return _people(last, alone)
    # "Promoted 2 engineers to Staff Engineer": a promotion given to someone named after the verb.
    verb = max((i for i, word in enumerate(words) if word in PROMOTES), default=None)
    if verb is None or verb == len(words) - 1 or any(word in ALONGSIDE for word in words[verb + 1:]):
        return False
    named = raw[verb + 1:-1]
    return (_people(words[-1], verb == len(words) - 2)
            or (0 < len(named) <= 3 and all(word[:1].isupper() for word in named)))


# Verbs that promote someone else to a title: "Promoted 2 engineers to Staff Engineer", "grew 2 engineers to ...".
PROMOTES = {"promoted", "elevated", "advanced", "moved", "bumped", "grew", "developed", "coached", "mentored",
            "sponsored", "guided", "helped", "brought"}
# Words that put the candidate beside the people promoted: "promoted with 2 engineers to Staff Engineer".
ALONGSIDE = {"with", "alongside", "along", "together", "beside", "like", "and"}
# What the candidate did to the people "I" names in "engineers I hired were promoted".
MANAGED = {"hired", "mentored", "managed", "led", "coached", "trained", "recruited", "onboarded", "supervised",
           "interviewed", "brought", "grew", "taught", "sponsored", "nominated", "recommended", "promoted", "developed"}


def known_titles(sources: str) -> set[tuple[str, ...]]:
    """The titles the sources hold as the candidate's: each role heading's and headline's title, each title of a role
    line that isn't about someone else, and each title a line plainly claims for the candidate (#283, #351)."""
    known: set[tuple[str, ...]] = set(ORDINARY_TITLES)
    rows = [row.strip() for row in sources.splitlines()]
    # A section for other people or goals approves nothing: "## References", "## Career goals" (#380).
    elsewhere = _sections_elsewhere(rows)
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
                and not any(_bare(word) in ROLE_LINE_HEDGES for word in _title_line(row).split())):
            parts = _role_parts(row)
            if not any(_hedged_part(part) for part in parts if not _title_field(part)):
                known.update(_role_line_titles(parts))
    vocab = set(RANKS) | QUALIFIERS | ROLE_NOUNS | {word for title in known for word in title}
    employers = frozenset(_bare(word) for row in rows if row.startswith("### ")
                          for word in (_role_parts(row)[:1] or [""])[0].split()) - {""}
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
    return known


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


def _held(key: tuple[str, ...], known: set[tuple[str, ...]]) -> bool:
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


def _named(phrase: str, rows: list[str]) -> bool:
    """Whether the sources, given as their lines as the title check reads them, write this title word for word, in
    any case, as anyone's."""
    pattern = _phrase_pattern(phrase)
    return any(pattern.search(row) for row in rows)


def _sentence_words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[\w'+]+", without_citations(text).lower().replace("’", "'")))


def _source_sentences(sources: str) -> set[tuple[str, ...]]:
    return {_sentence_words(said) for row in sources.splitlines() for said in SENTENCE_END.split(_title_line(row))}


class _Sentences:
    """A line's sentences, split once, each compared with the sources' the first time it's asked about, so a long line
    costs no more per title than a short one (#369)."""

    def __init__(self, text: str, said: set[tuple[str, ...]]) -> None:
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


def title_errors(body: str, sources: str, guard: dict[str, Any], label: str, kind: str = "resume", target: str = "") -> list[str]:
    """Titles the draft gives that the record doesn't hold. Role headings are checked against the heading source on
    their own, and a letter's greeting names its reader, so neither is read here. The job's own title may head a
    resume, as what it's applying for, and a letter may name it anywhere; in a resume's body it's a claim like any
    other. A title under headline_titles in [guard] passes on the headline alone: approving what a resume calls you
    isn't approving a role you held."""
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
    named: dict[str, bool] = {}
    rows: list[str] | None = None
    for row in body.splitlines():
        row = row.strip()
        if row in sourced or (kind == "resume" and row.startswith(("### ", "#### "))) or GREETING.match(row):
            continue
        on_headline = row.startswith("= ")
        allowed = known | headline if on_headline else set(known)
        if role and (on_headline or kind in ("letter", "answer")):
            allowed.add(role)
        words = _Words(row)
        sentences: _Sentences | None = None
        # Where the next title is looked for in the line as written. Titles come in order, so each search starts where
        # the last one was found, and the line is read through once however many titles it gives (#369).
        cursor = 0
        for phrase, key, before, start, end, several in _claims(words, own):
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
            if _promotes_others(before, words.after(end)):
                if phrase.lower() not in named:
                    rows = rows if rows is not None else [_title_line(row) for row in sources.splitlines()]
                    named[phrase.lower()] = _named(phrase, rows)
                if named[phrase.lower()]:
                    continue
            # Quoted as the draft writes it, "Staff-level", "Sr." and "V.P." included, and without a possessive, so a
            # search of the draft finds it. Once one isn't found, the rest of the line is quoted as read (#383).
            phrase = re.sub(r"(?:'s|’s|(?<=s)'|(?<=s)’)$", "", phrase)
            pattern = re.compile(r"[\s/.\-‐‑*_`]+".join(_written_word(word) for word in phrase.split()), re.I)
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
            message = _title_message(label, phrase, several, hint, _looks_denied(before),
                                     _fuller(raised or key, allowed, rows), where)
            if message not in given:
                given.add(message)
                errors.append(message)
    return errors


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
            words[k - 1] in INSTEAD or _title_word(words[k - 1]) in ROLE_NOUNS):
        k -= 1
    if not k:
        return False
    word = words[k - 1]
    return word in NOT_HELD | {"no", "nor"} or word.endswith("n't") or (word == "than" and k > 1 and words[k - 2] == "rather")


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


def _company_in_body(body: str, company: str, label: str, vocab: set[str], sources: str) -> list[str]:
    """A warning for each sentence of a letter's body that names the company it's sent to. Its greeting, first
    paragraph and last paragraph may name it; between them it can read as a claim of work there or on its products.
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
    for block in prose[1:-1]:
        for sentence in re.split(r"(?<=[.!?])\s+", block):
            if named.search(sentence):
                warnings.append(f"{label} names {company.strip()} outside its opening and closing paragraphs, where it can "
                                f"read as your own experience: {' '.join(sentence.split())[:120]!r}")
    return warnings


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


def check_brief(text: str, cfg: dict[str, Any], sources: str, company: str = "", title: str = "", posting: str = "") -> tuple[list[str], list[str]]:
    """Check an interview prep brief.

    It's private notes, so it has no name or contact line to match, and it may repeat what the posting
    says. What it has you say still has to be true: nothing confidential, no unsupported claim, and no
    number that neither the fact bank nor the posting holds. A link is blocked too, since a posting
    could try to have one passed along to you.
    """
    errors, warnings = [], []
    guard = cfg["guard"]
    errors += disguises(text, "Brief")
    text, sources, company, title, posting = (matchable(part) for part in (text, sources, company, title, posting))
    company, title = _as_name(company, NAME_WORDS["company"]), _as_name(title, NAME_WORDS["title"])

    for pattern, where in blocked_patterns(cfg):
        match = re.search(pattern, text, re.I)
        if match:
            errors.append(confidential("Brief", match, where))

    unsupported, disclaimed = _unsupported(text, guard["unsupported"], disclaimer_patterns(guard), "Brief")
    twice, disclaimed = denials(text, disclaimed, "Brief", disclaimer_patterns(guard), unsupported)
    unsupported += twice
    errors += unsupported

    body = set_aside(set_aside(text, company), title)
    for span in disclaimed:
        body = body.replace(span, " ")
    own = own_links(sources)
    for line in (line.strip() for line in body.splitlines()):
        if link(line, own):
            errors.append(f"Brief contains a link or web address: {line[:120]!r}")
        placeholder = PLACEHOLDER.search(line)
        if placeholder:
            errors.append(f"Brief has an unfilled placeholder: {placeholder.group(0)!r}")

    known = without_contact(sources) + "\n" + posting
    errors += number_errors("Brief", body, known, "that aren't in the fact bank or the posting")
    # A denial's numbers are the line under "Unsupported" it denies, or the posting's (#284, #326).
    denied = [(span, set_aside(set_aside(span, company), title)) for span in dict.fromkeys(disclaimed)]
    errors += denial_errors("Brief", denied, guard["unsupported"], unsupported_text(cfg), posting)

    # A term from the posting alone is a requirement, not something you can claim.
    plain = "\n".join(_clean_markup(line) for line in body.splitlines())
    allowed = vocabulary(f"{company} {title}") | {w.lower() for w in guard.get("ordinary_words", [])}
    unclaimed = _novel_terms(plain, vocabulary(sources), allowed)
    asked_for = vocabulary(posting)
    from_posting = [term for term in unclaimed if term.lower().strip("+") in asked_for]
    from_nowhere = [term for term in unclaimed if term not in from_posting]
    if from_posting:
        warnings.append(f"Named in the posting but not in your fact bank, so make sure the brief treats them as gaps: {', '.join(from_posting[:15])}")
    if from_nowhere:
        warnings.append(f"Brief names terms that aren't in your fact bank or the posting: {', '.join(from_nowhere[:15])}")
    return errors, warnings


def check_resume_structure(text: str, cfg: dict[str, Any], reference: str | None = None,
                           confirmed: frozenset[str] | None = None, claims_out: list[str] | None = None) -> tuple[list[str], list[str]]:
    """The draft's employers, titles and dates against the heading source. `reference` is that source's text when the
    caller has read it already, as check_application does so that what it hashes is what was compared. A line you
    confirmed as honest isn't held to it, as in check_text, and claims_out gains each role finding."""
    errors: list[str] = []
    warnings: list[str] = []
    source = ROOT / cfg["guard"]["heading_source"]
    if reference is None and source.exists():
        reference = confirmations.without(source.read_text(encoding="utf-8"))
    if reference is None:
        # Nothing to compare the employers, titles and dates with, so nothing can pass that check.
        return [f"heading_source under [guard] in profile/search.toml is {cfg['guard']['heading_source']!r}, which isn't in "
                "your workspace. Point it at your own master resume."], warnings
    roles_found = role_errors(_unconfirmed(text, confirmed_lines(cfg) if confirmed is None else confirmed), reference)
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


def experience_title_errors(body: str, sources: str, label: str) -> list[str]:
    """Each title a draft gives as experience you have, right before "experience", that the record doesn't hold. The
    job's own title is no exception: "My Principal ... experience" claims it (#400)."""
    errors: list[str] = []
    known: set[tuple[str, ...]] | None = None
    for row in body.splitlines():
        row = row.strip()
        if row.startswith(("#", "= ", "@")):
            continue
        text = _title_line(row)
        for found in EXPERIENCE_TITLE.finditer(text):
            words = found.group(1)
            spans = [(phrase, key) for phrase, key, _before, start in _title_spans(words)
                     if start + len(phrase) == len(words.rstrip())]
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
                if not _held(key, known) and message not in errors:
                    errors.append(message)
    return errors


def role_errors(text: str, reference: str, company: str = "", target: str = "", sources: str = "") -> list[str]:
    """The employers, titles and dates a resume or letter prints that the heading source doesn't hold as written. The
    builder prints a letter's role headings as it prints a resume's, so both are held to the record (#282). `company`
    and `target` are the employer and title applied for: a letter may name that title at that company, as what it's
    applying for, but at no employer on record, and gives no other title at an employer the record doesn't have (#324)."""
    errors: list[str] = []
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
    dates = _record_dates(reference)
    employed = _employer_dates(reference)
    licences = _licences(reference)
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
                    else _dates_wrong(line, roles, dates, employed) or ""))
            continue
        # In a sentence too, a title named with an employer has to be one held there: "As Principal Firmware Engineer
        # at Lakeshore Instruments, I built ..." is a role the record doesn't hold, though each half is on it (#312).
        if line.startswith(("@", "### ", "#### ")):
            continue
        paired = _mispaired(line, roles, target)
        if paired:
            errors.append(f"Employer, title or dates differ from your record: {line[:160]!r} names {paired[0]!r} at "
                          f"{paired[1]!r}, which your record doesn't hold.")
            continue
        elsewhere = _held_elsewhere(line, roles, company, target, sources or reference)
        if elsewhere:
            errors.append(f"Employer, title or dates differ from your record: {line[:160]!r} names {elsewhere[0]!r} at "
                          f"{elsewhere[1]!r}, which isn't an employer on your record{elsewhere[2]}. Name a title only "
                          "where your record holds it, and the job's own only as the role you're applying for.")
            continue
        held_at = _job_title_held_at(line, roles, target, company, sources or reference)
        if held_at:
            phrase, name, what = held_at
            errors.append(f"Employer, title or dates differ from your record: {line[:160]!r} names {phrase!r} at {name!r}, "
                          + ("which your record doesn't hold." if what == "record" else
                             f"which isn't an employer on your record{', but the company you are applying to' if what == 'applied' else ''}. "
                             "Name a title only where your record holds it, and the job's own only as the role you're applying for."))
            continue
        aimed = _job_title_held(line, roles, target)
        if aimed:
            errors.append(f"Employer, title or dates differ from your record: {line[:160]!r} reads as holding {aimed!r}, "
                          "the job's own title, which your record doesn't hold. Name it only as the role you're applying "
                          f"for, as in \"applying for the {aimed} role\".")
            continue
        # And the dates it gives that role, however they're written: "since 2017", "2017 onward", "from 2017 to 2026" (#337).
        for sentence in _sentences(line):
            wrong = _dates_wrong(sentence, roles, dates, employed)
            if wrong:
                errors.append(f"Employer, title or dates differ from your record: {sentence.strip()[:160]!r}{wrong}")
    return errors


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
    return any(len(phrase.split()) == len(words) for phrase, _key, _before, _start in _title_spans(part))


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


def _employer_named(employer: str, others: list[str]) -> re.Pattern[str]:
    """An employer's name in a line: whole in any case, or its first word alone, capitalized, when that word is long
    enough to be a name and no other employer on record starts with it."""
    words = employer.split()
    whole = r"\s+".join(re.escape(word) for word in words)
    first = words[0] if len(words) > 1 else ""
    short = (len(first) >= 4 and first not in ORDINARY_CAPS and _title_word(first) not in ROLE_NOUNS
             and not any(other.split()[0] == first for other in others if other != employer))
    alone = rf"|{re.escape(first[0].upper())}(?i:{re.escape(first[1:])})" if short else ""
    return re.compile(rf"(?<!\w)(?:(?i:{whole}){alone})(?!\w)")


# An employer's name, as a draft may write one: words in capitals or starting with a digit, or one like "iRobot".
_EMPLOYER_WORD = r"(?:[A-Z0-9][\w&'’.-]*|[a-z]+[A-Z][\w&'’.-]*)"
_EMPLOYER_NAME = rf"{_EMPLOYER_WORD}(?:[ \t]+(?:{_EMPLOYER_WORD}|of|and|&|de|du|la|von|van))*?"
# What may follow a name that ends there: the end of a clause, a date, or a word that starts a new phrase.
_NAME_END = (r"(?=\s*(?:$|[.,;:!?)\]|—–(]|\s[-‐‑]\s)|\s+(?:as|from|since|in|until|till|through|between|and|or|for|where|"
             r"when|during|on|before|after|then|while|to|at|with|until|(?-i:I|We|we))\b|\s+(?:19|20)\d\d\b)")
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
LOOSE_INTRODUCERS = {"with", "for", ","}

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
# had since 2023", "Your Principal ... role matches mine" (#400). Only right after it, so "..., building on the role I
# held at ..." is about another role, and only where the verb ends the clause or goes on to where or when, so "..., which
# I had hoped to see" and "... role I had in mind" are no claim.
_HELD_END = (r"(?=\s+(?:at|for|since|before|until|from|with|there|here|today|now|currently|already|myself|previously"
             r"|in\s+(?:19|20)\d\d)\b|\s*(?:[,.;:!?)]|$))")
HELD_NEXT = re.compile(
    r"(?:\s+(?:role|position|title|job|post|opening))?"
    r"(?:\s*,?\s*(?:(?:the|a|an)\s+(?:same\s+)?(?:title|role|position|job|post)\s+)?(?:(?:which|that)\s+)?"
    r"I(?:['’]ve|\s+have|\s+had)?\s+(?:already\s+|also\s+|once\s+|previously\s+|long\s+|currently\s+|still\s+)?"
    rf"(?:held|hold|had|filled|fill|occupied|occupy){_HELD_END}"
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
    rf"(?:the|a)\s+(?:same\s+|very\s+)?(?:title|role|position|post)\s+(?:that\s+)?I\s+{_ADVERBS}(?:hold|have|held|had)"
    r"(?=\s*(?:[.,;:!?)]|$)|\s+(?:now|today|currently|already|at|with|for|since|here|there|myself)\b)"
    r"|\b(?:it|that|this|which)?(?:['’]s|\s*\bis|\s*\bwas)\s+(?:also\s+|already\s+)?my\s+(?:(?:current|present|own|existing"
    r"|old|former|previous|last|day|actual)\s+)?(?:title|role|position|job)\b"
    rf"|\b(?:as\s+)?I\s+(?:was|am|have\s+been|['’]ve\s+been|had\s+been)\s+{_ADVERBS}one{_BACK_END}", re.I)
# Or right after it, with the title the subject: "The ... role is the role I hold now", "... is the same job I do
# today", "Your ... role is exactly what I do now" (#420). Only there: in "Your ... role asks for motor control, which
# is what I do now" what you do is motor control.
IS_WHAT_I_DO = re.compile(
    rf"(?:\s+(?:role|position|title|job|post|opening))?\s+(?:is|was)\s+{_ADVERBS}(?:exactly\s+|just\s+|precisely\s+)?"
    rf"(?:(?:the|a)\s+(?:same\s+|very\s+)?(?:title|role|position|job|post|work)\s+(?:that\s+)?|what\s+)I\s+{_ADVERBS}"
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
AS_WOULD = re.compile(r"\s*,\s*(?:I|we)(?:\s+(?:would|will|could|can|might|plan|intend|hope|aim|expect|want)\b|['’](?:d|ll)\b)",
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
                    sources: str = "") -> tuple[str, str, str] | None:
    """A title the line gives as held at an employer the record doesn't have, as (title, employer, what it is), or
    None: "I was Senior Firmware Engineer at Globex Automation". The employer may come after the title, by "at",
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
    spans = _title_spans(text)
    covered = _Nearby([(start, start + len(phrase)) for phrase, _key, _before, start in spans])
    sourced: dict[str, bool] = {}

    def recorded(name: str) -> bool:
        return any(_employer_named(known, list(roles)).match(name) for known in roles)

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

    def add(found: re.Match[str] | None, follows: int, introducer: str | None = None, offset: int = 0) -> None:
        if found:
            loose.append((found.start(1) + offset, found.group(1),
                          found.group(0)[:found.start(1) - found.start()].strip().lower() if introducer is None else introducer,
                          follows))

    for m in AT_EMPLOYER.finditer(text):
        add(m, -2)
    for m in CLEFT_THAT.finditer(text):
        add(CLEFT_AT.search(text, max(0, m.start() - AFTER_CHARS), m.start()), -2, "at")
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
    leading = LEADING_EMPLOYER.match(text)
    if leading and any(start == leading.end() for _phrase, _key, _before, start in spans):
        add(leading, -2)
    # A time set apart in commas or brackets doesn't end the clause: "Senior Firmware Engineer, for three years, at ...".
    timeless = TIME_APART.sub(lambda m: re.sub(r"[,()]", " ", m.group(0)), text)
    for phrase, _key, _before, start in spans:
        end = start + len(phrase)
        add(TITLE_AT.match(text, end) or TITLE_AT_LOWER.match(text, end), start)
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
    for at, written, introducer, follows in loose:
        name = re.sub(r"['’]s?$", "", written.rstrip("."))
        # A capitalized word that opens the sentence isn't part of the name: "Then Acme Robotics hired me".
        while " " in name and name.split()[0].lower() in NAME_OPENERS | ORDINARY_CAPS | DATE_WORDS:
            name = name.split(None, 1)[1]
        at += max(written.find(name), 0)
        if applied is not None and applied.match(name) and not recorded(name):
            mentions.append((at, at + len(name), name, "applied", follows))
            continue
        if (recorded(name) or covered.overlapping(at, at + len(name))
                or re.fullmatch(r"[\d\s.,–-]+", name) or re.match(r"(?i:req|requisition|ref|job|id|no)\b", name)
                or name in ORDINARY_CAPS or name.lower() in DATE_WORDS | NAME_OPENERS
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
    for phrase, key, _before, start in spans:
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
            return phrase, nearest[2], ", but the company you're applying to"
        return phrase, nearest[2], ""
    return None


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
    own = before + " " + after
    return not (POINTS_TO_COMPANY.search(own) or EMPLOYED_BY_YOU.search(own) or YOUR_TITLE.search(before)
                or OF_YOURS.match(after))


# What sets a title apart from the company applied to, named before it: a new sentence, a semicolon, ", and I" (#418).
APART = re.compile(r"[.!?][\"”’)]*\s+(?=[A-Z0-9\"“])|;|,\s+(?:and|but|so)\s+(?=I\b)")
# Words that point a title back to the company applied to: "I was a nurse there", "I worked for them as ...", "on your
# team", "at the company" (#418).
POINTS_TO_COMPANY = re.compile(
    r"\b(?:there|here|(?:for|with)\s+(?:you|them)\b|(?:on|in|within|at)\s+(?:(?:one|some|each|all|two|three|several|many)"
    r"\s+of\s+)?your\b|(?:for|with)\s+your\s+(?:company|firm|team|business|organi[sz]ation|group|department|lab|trust|"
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


def _job_title_held(line: str, roles: dict[str, list[tuple[str, ...]]], target: str) -> str | None:
    """The job's own title, or one with words left out of it, given as one held where the record holds no such title,
    or None: "I already work as a Principal Robotics Software Engineer". A letter or an answer names it only as the role
    applied for, and a sentence that can't be read as that is blocked, since it could be read as a claim (#353)."""
    if not target.strip():
        return None
    every = {key for keys in roles.values() for key in keys}
    aim = _title_key(_title_line(target).split())
    text = _title_line(line)
    clauses: _Clauses | None = None
    claimed = set()
    for phrase, key, _before, start in _title_spans(text):
        claimed.add(start)
        if _held(key, {aim}) and not _held(key, every):
            clauses = clauses or _Clauses(text)
            if not clauses.applying(start, start + len(phrase)):
                return phrase
    # One the title check reads as the opening or the reader's, "applying for the ... role" or "Your ... role", is held
    # all the same when the words right after it say so: "..., which I held at ...", "... matches mine" (#400), or the
    # next clause or sentence points back at it: "...; I held that title at ...", ". It's the title I hold today" (#420).
    if HELD_NEXT.search(text) or POINTS_BACK.search(text) or IS_WHAT_I_DO.search(text):
        spans = _spans(_Words(text))
        starts = sorted(start for _phrase, _key, start, _end, _plural in spans)
        for phrase, key, _start, end, _plural in spans:
            if _held(key, {aim}) and not _held(key, every) and _held_back(text, end, _next_start(starts, end)) is not None:
                return phrase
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
        known = next((employer for employer in roles if _employer_named(employer, list(roles)).fullmatch(name)), None)
        if known is not None:
            if not _held(key, set(roles[known])):
                return phrase, name, "record"
        elif applied is not None and applied.match(name):
            return phrase, name, "applied"
        elif name not in ORDINARY_CAPS and not _phrase_pattern(name).search(sources):
            return phrase, name, "unknown"
    return None


def _mispaired(line: str, roles: dict[str, list[tuple[str, ...]]], target: str = "") -> tuple[str, str] | None:
    """A title a line names beside an employer on record that held no such role, as (title, employer as written), or
    None. Each title is paired with the employer named nearest it, so "Before Northbridge Robotics, I was an Embedded
    Software Engineer at Lakeshore Instruments" pairs the title with Lakeshore. A title the record doesn't hold at all is
    title_errors' to report."""
    every = {key for keys in roles.values() for key in keys}
    # The job's own title, which a letter may name, isn't held at an employer on record unless the record says so.
    aim = _title_key(_title_line(target).split()) if target.strip() else None
    clauses: _Clauses | None = None
    for phrase, key, near, start, end in _paired(line, roles):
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
            return phrase, near[3]
    return None


def _paired(line: str, roles: dict[str, list[tuple[str, ...]]]
            ) -> list[tuple[str, tuple[str, ...], tuple[int, int, str, str] | None, int, int]]:
    """Each title a line names, with the employer on record named nearest it, as (start, end, employer, as written),
    or None when it names none, and where the title starts and ends in _title_line(line)."""
    if not roles:
        return []
    text = _title_line(line)
    titles = [(phrase, key, start, start + len(phrase)) for phrase, key, _before, start in _title_spans(text)]
    placed = _Nearby([(start, end) for _p, _k, start, end in titles])
    mentions = [(found.start(), found.end(), employer, found.group(0))
                for employer in roles if roles[employer]
                for found in _employer_named(employer, list(roles)).finditer(text)
                if not placed.overlapping(found.start(), found.end())]
    nearby = _Nearby(mentions)
    return [(phrase, key, min((mentions[i] for i in nearby.around(start, end)),
                              key=lambda m: max(m[0] - end, start - m[1], 0)) if mentions else None, start, end)
            for phrase, key, start, end in titles]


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
LICENCE_HEADING = re.compile(r"##\s+(?=.*\b(?:certifications?|certificates?|licen[cs]es?|licensure|licensing|credentials?"
                             r"|registrations?|accreditations?)\b)", re.I)


def _licences(reference: str) -> list[set[str]]:
    """The parts of each line the record lists under a heading over licences, as a line shaped like a role there may
    give them (#459)."""
    found: list[set[str]] = []
    listed = False
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith(("# ", "## ")):
            listed = bool(LICENCE_HEADING.match(line))
        elif listed and not line.startswith("#"):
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
    return seal.changed(recorded, now)


def changed_since(folder: Path, checked: dict[str, Any]) -> list[str]:
    """Which of the files that passed have changed or gone since, plus a cover letter or a built document added
    afterwards. A pass recorded before the paste-box .txt files were covered says nothing about them."""
    covers_txt = any(name.endswith(".txt") for name in checked)
    added = {p.name for p in folder.iterdir() if p.is_file() and _built(p) and (covers_txt or p.suffix != ".txt")} \
        if folder.is_dir() else set()
    names = set(checked) | {"cover-letter.md"} | added
    now = {name: seal.file_digest(folder / name) for name in names}
    return sorted(name for name in names if checked.get(name) != now[name])


def not_covered(folder: Path, cfg: dict[str, Any], result: dict[str, Any] | str | None) -> str:
    """Why a job's last assay verdict doesn't vouch for its folder as it is now, or "" when it does.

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
    files = changed_since(folder, checked)
    if files:
        reasons.append(f"{', '.join(files)} changed after the assay passed the draft.")
    sources = sources_changed(cfg, result.get("checked_sources"))
    if CHECKER_KEY in sources:
        sources.remove(CHECKER_KEY)
        reasons.append("The assay was updated after it passed the draft, and may judge it differently now.")
    if sources:
        reasons.append(f"{', '.join(sources)} changed after the assay passed the draft, so the pass no longer vouches for it.")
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
    """How many of the skill terms the posting uses also appear on the resume, each named as the posting writes it."""
    covered: list[str] = []
    missing: list[str] = []
    for pattern, _weight in cfg["scoring"]["keywords"]:
        found = re.search(pattern, description, re.I)
        if found:
            (covered if re.search(pattern, resume, re.I) else missing).append(term_label(found))
    wanted = len(covered) + len(missing)
    pct = round(100 * len(covered) / wanted) if wanted else None
    return {"pct": pct, "covered": covered, "missing": missing}


def prose_role_errors(text: str, cfg: dict[str, Any], heading_source: str | None, company: str = "", title: str = "",
                      sources: str = "") -> list[str]:
    """The roles a letter or an answer gives, held to the record as a resume's are. Either has no timeline to keep
    whole, and with no heading source a resume is blocked for it already. `sources` are the approved sources' text,
    whose names after "with" or "for" are tools or customers more often than employers."""
    reference = heading_source if heading_source is not None else _source_text(cfg["guard"]["heading_source"]) or None
    return role_errors(_own_name_aside(text, cfg), reference, company, title, sources) if reference is not None else []


def _own_name_aside(text: str, cfg: dict[str, Any]) -> str:
    """The text with your own name blanked where it starts a line before a comma or a dash, as under a sign-off in "Alex
    Rivera, Principal Firmware Engineer", so it isn't read as the employer of the title after it (#468). The title, and an
    employer after it, are read as before."""
    name = str((cfg.get("candidate") or {}).get("name") or "")
    if not name.strip():
        return text

    def aside(found: re.Match[str]) -> str:
        return found[1] + " " * len(found[2]) if signs_as(found[2].strip("*_ "), name) else found[0]

    return re.sub(r"^([ \t>*_]*)([^,—–\n]{1,80}?)(?=,|\s+-{1,2}\s|\s*[—–])", aside, text, flags=re.M)


def check_drafts(drafts: dict[str, str], cfg: dict[str, Any], sources: str, heading_source: str | None, company: str,
                 title: str, posting: str = "", source_key: str = "", source_id: str = "",
                 terms_out: list[str] | None = None, confirmed: frozenset[str] | None = None,
                 claims_out: dict[str, list[str]] | None = None) -> dict[str, tuple[list[str], list[str]]]:
    """The text checks on a draft's documents, by file name: resume.md and, if it's there, cover-letter.md. What a
    folder holds is judged by check_application, and text not saved yet, such as an edit on the dashboard, by this.
    terms_out, when given, gains each term the resume is blocked for as not in the sources. confirmed is the lines you
    confirmed as honest (see check_text), and claims_out, when given, gains each document's title and role findings."""
    found: dict[str, tuple[list[str], list[str]]] = {}
    confirmed = confirmed_lines(cfg) if confirmed is None else confirmed
    claims: dict[str, list[str]] = {name: [] for name in drafts}
    if "resume.md" in drafts:
        resume = drafts["resume.md"]
        errors, warnings = check_text(resume, "resume", cfg, sources, company, title, posting=posting, record=heading_source,
                                      terms_out=terms_out, confirmed=confirmed, claims_out=claims["resume.md"])
        more_errors, more_warnings = check_resume_structure(resume, cfg, heading_source, confirmed, claims["resume.md"])
        found["resume.md"] = (errors + more_errors, warnings + more_warnings)
    if "cover-letter.md" in drafts:
        letter = drafts["cover-letter.md"]
        errors, warnings = check_text(letter, "letter", cfg, sources, company, title, posting=posting,
                                      requisition=requisitions(posting, source_key, source_id), record=heading_source,
                                      confirmed=confirmed, claims_out=claims["cover-letter.md"])
        # A letter has no timeline to keep whole, but a role it prints is held to the record as a resume's is. With no
        # heading source the resume is blocked for it already.
        roles = prose_role_errors(_unconfirmed(letter, confirmed), cfg, heading_source, company, title, sources)
        claims["cover-letter.md"] += roles
        found["cover-letter.md"] = (errors + roles, warnings)
    if claims_out is not None:
        for name, said in claims.items():
            claims_out.setdefault(name, []).extend(said)
    return found


# The most lines of one document offered to confirm at once. Each costs a check of its own, and a draft with more lines
# blocked for titles than this needs rewriting more than confirming line by line. The rest are listed, saying so.
CONFIRMABLE_LINES = 10
# Why a line the check blocks for a title or a role can't be confirmed, when it isn't the line itself (confirmed.refusal).
NOT_A_SOURCE = (f"{FACTS_FILE} isn't one of the approved_sources under [guard] in profile/search.toml, so a line "
                "confirmed there would count for nothing. Add it back to approved_sources to confirm a line.")
ABSOLUTE = ("This line also names something under “Do not use” or “Unsupported”, or holds a link or a placeholder, "
            "which no confirmation covers. Take that out first.")


def confirmable(drafts: dict[str, str], cfg: dict[str, Any], sources: str, heading_source: str | None, company: str,
                title: str, posting: str = "", source_key: str = "", source_id: str = "",
                confirmed: frozenset[str] = frozenset()) -> dict[str, list[dict[str, Any]]]:
    """The lines of each draft blocked for a title or a role, by file name (#417), as [{"line": n, "text": the line as
    the file has it, "stored": as the fact bank would hold it, "errors": the title and role findings confirming it
    would cover, "still": the findings that point at it and that confirming leaves, "refused": why it can't be
    confirmed, when it can't}], counting from 1. A line with no "refused" can be confirmed. Confirming covers "errors"
    only: its numbers, terms and citations are checked as before, so "still" goes on blocking it.

    A line offered counts only if the check itself says so: with every other such line confirmed, a finding is left that
    isn't there with this one confirmed too. Pointing by what a finding quotes would offer every line that names the
    title. A line never offered is only listed, so it is read that cheaper way, from what confirming every line clears.
    A line that names anything under "Do not use" or "Unsupported", holds what a confirmation never covers, such as a
    link, a placeholder or hidden characters, or is only a title, is listed with the reason and never offered, and so
    is every line while facts.md isn't an approved source, and every line that could be offered past the first
    CONFIRMABLE_LINES that are."""
    guard = cfg["guard"]
    blocked = [pattern for pattern, _where in blocked_patterns(cfg)]
    own = own_links(sources)
    readable = FACTS_FILE in guard["approved_sources"]

    def judged(name: str, text: str, also: frozenset[str]) -> tuple[list[str], list[str]]:
        """A document's title and role findings, and all its findings, with the lines `also` confirmed too."""
        said: dict[str, list[str]] = {}
        found = check_drafts({name: text}, cfg, sources, heading_source, company, title, posting, source_key, source_id,
                             confirmed=confirmed | also, claims_out=said)
        return said.get(name, []), found[name][0]

    def absolute(row: str) -> bool:
        # Read as it prints, as check_text reads it: a citation such as [#id] is no placeholder.
        text = matchable(printed(row))
        for pattern in [*blocked, *guard.get("unsupported", [])]:
            try:
                if re.search(pattern, text, re.I):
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
        everything = judged(name, text, frozenset())[0]
        candidates: dict[str, int] = {}
        pointed: dict[int, list[str]] = {}  # What each line's findings quote, for the lines no check of their own reads.
        for mark in locate(text, everything):
            pointed.setdefault(mark["line"], []).extend(mark["errors"])
            row = rows[mark["line"] - 1]
            line_key = confirmations.key(row)
            if line_key and line_key not in confirmed and line_key not in candidates:
                candidates[line_key] = mark["line"]
        if not candidates:
            continue
        # Read with every candidate confirmed, so a finding left over is no candidate's, however many there are.
        every = frozenset(candidates)
        rest_claims, left = judged(name, text, every)
        rest = set(rest_claims)
        listed = []
        offered = 0
        for line_key, number in candidates.items():
            row = rows[number - 1]
            refused = confirmations.refusal(row) or (ABSOLUTE if absolute(row) else None) or (
                None if readable else NOT_A_SOURCE)
            # A line that could be offered is checked on its own, so one the check doesn't block isn't offered. One that
            # can't be, or comes past the first CONFIRMABLE_LINES offered, is read from what its findings quote that
            # confirming every line clears, as a check each would cost the square of the draft's length (#434, #465).
            if refused or offered >= CONFIRMABLE_LINES:
                own_findings = list(dict.fromkeys(error for error in pointed.get(number, []) if error not in rest))
            else:
                own_findings = [error for error in judged(name, text, every - {line_key})[0] if error not in rest]
            if not own_findings:
                continue
            if not refused and offered >= CONFIRMABLE_LINES:
                listed.append(entry(number, row, own_findings, [], (
                    f"It's blocked for a title or a role, and only the first {CONFIRMABLE_LINES} such lines are offered "
                    "at once. Confirm the ones above that are true, then Check again, or rewrite the draft: this many "
                    "usually means it needs it.")))
                continue
            # What goes on blocking it once confirmed, such as a number, a term or a citation: what's left with it
            # confirmed that isn't there without the line at all.
            gone = set(judged(name, "\n".join("" if at == number - 1 else other for at, other in enumerate(rows)), every)[1])
            still = [error for error in left if error not in gone]
            offered += not refused
            listed.append(entry(number, row, own_findings, still, refused))
        if listed:
            found[name] = listed
    return found


# What a finding quotes: a repr in quotes, or the list after its last colon. Words this short or this common would
# mark lines that only happen to hold them.
# A quote opens away from a word and closes before a non-word, so the apostrophe of "doesn't" opens nothing.
QUOTED = re.compile(r"(?<!\w)'([^\n]{2,}?)'(?!\w)|(?<!\w)\"([^\n]{2,}?)\"(?!\w)")
LISTED = re.compile(r":\s+([^:]+?)(?:\.\s|\.$|$)")
LOCATE_MIN = 2
LOCATE_WHOLE = 40


def locate(text: str, errors: list[str]) -> list[dict[str, Any]]:
    """Which lines of `text` each finding is about, as [{"line": n, "errors": [...]}], counting from 1. A finding is
    placed by what it quotes from the draft, so one that quotes nothing, such as a missing section, is about the whole
    document and marks no line. This only points: the verdict is check_text's, never this."""
    lines = text.split("\n")
    marks: dict[int, list[str]] = {}
    for error in errors:
        pieces = [a or b for a, b in QUOTED.findall(error)]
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


def old_names(folder: Path, cfg: dict[str, Any], company: str) -> list[Path]:
    """The documents in a folder named as finish once named this job's, before the company's name or the candidate's
    changed, and not as it names them now. Finish builds under the new name, so nothing rebuilds or checks these (#316).
    Without the company the job has on record, the name finish gives is unknown, so none is called old."""
    from .pipeline import file_prefix, file_token
    if not company.strip():
        return []
    named = {f"{file_prefix(cfg)}_{kind}_{file_token(company)}" for kind in ("Resume", "Cover_Letter")}
    return [path for path in sorted(folder.iterdir()) if path.is_file() and _built(path) and SENT_BUILD.search(path.stem)
            and path.stem not in named and not (LETTER_DOCUMENT in path.name and not (folder / "cover-letter.md").exists())]


# Where finish puts a document it built under an older name, when it builds the new one. Pyrite never deletes your
# documents unasked, so the old one is kept, out of the way of the pass.
SUPERSEDED_FOLDER = "superseded"


def approved_contact(cfg: dict[str, Any]) -> str | None:
    """The contact line the fact check holds every draft to, as it reads it: the first "@ " line in the approved sources,
    in the order search.toml lists them."""
    for rel in cfg["guard"]["approved_sources"]:
        try:
            text = source_body(rel, _decode((ROOT / rel).read_bytes()))
        except (OSError, UnicodeDecodeError):
            continue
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
    use up tries: a build that failed, or a document left under an older name."""
    return bool(report.get("old_names")) or any(error.startswith("Build failed") for error in report.get("errors") or [])


def check_application(folder: Path, cfg: dict[str, Any], company: str, title: str, description: str = "",
                      source_key: str = "", source_id: str = "", names: bool = True,
                      rebuilding: bool = False) -> dict[str, Any]:
    """Run every gate over an application folder. source_key and source_id are the job's, which name its requisition.

    `names` says whether `company` is the one the job has on record and its documents can still be rebuilt, so a
    document under any other name is one left from before a change. It isn't for a folder named by path, or a job
    you've applied to, whose documents are the record of what went. `rebuilding` is finish's check before it builds:
    a document under an older name doesn't block it then, since finish puts it aside once the new one is built, and the
    report lists it under `superseded` for that. Otherwise it blocks, listed under `old_names`.

    A pass records, under `checked` and `checked_sources`, a hash of the bytes this check read: each draft and built
    document, and each source it was judged against. Hashing a second read instead would let a file saved in between
    be recorded as passed without ever being checked."""
    errors, warnings = [], []
    confirmed: set[str] = set()
    sources, heading_source, checked_sources = _sealed_sources(cfg, confirmed)
    warnings += [f"approved_sources under [guard] in profile/search.toml names {rel!r}, which isn't in your workspace, "
                 "so nothing in it counts as a source." for rel in missing_sources(cfg)]
    posting = description or saved_posting(folder)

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
    for found_errors, found_warnings in check_drafts(drafts, cfg, sources, heading_source, company, title, posting,
                                                     source_key, source_id, terms_out=blocked_terms,
                                                     confirmed=frozenset(confirmed)).values():
        errors += found_errors
        warnings += found_warnings

    if not (folder / "notes.md").exists():
        warnings.append("notes.md is missing.")

    # Finish names what it builds after the candidate and the company. A document under any other name, left from
    # before either changed, is rebuilt and checked by nothing, so it isn't sealed into the pass (#316). Once sent,
    # the folder is a record, and what it holds was named when it went.
    stale = old_names(folder, cfg, company) if names and not sent_copies(folder) else []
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

    guard = cfg["guard"]
    for pdf in sorted(folder.glob("*.pdf")):
        if pdf in stale:
            continue
        pages = _pages(pdf)
        is_letter = "Cover_Letter" in pdf.name
        limit = guard["max_letter_pages"] if is_letter else guard["max_resume_pages"]
        if pages is None:
            warnings.append(f"Couldn't read the page count of {pdf.name}.")
        elif pages > limit:
            errors.append(f"{pdf.name} is {pages} pages; the limit is {limit}.")

    drafter = drafter_versions(folder)
    sent = sent_copies(folder)
    if not sent:
        warnings += _rebuild_advice(drafter)

    overlap = keyword_overlap(resume, description, cfg) if description else None
    report = {"ok": not errors, "errors": errors, "warnings": warnings, "overlap": overlap, "drafter": drafter}
    if blocked_terms:
        report["blocked_terms"] = blocked_terms
    if stale and (report["ok"] or not rebuilding):
        # Under its own key while finish rebuilds, since then they're its to put aside, not something the check found.
        # A check that fails builds nothing, so finish puts nothing aside, and the report names none (#364).
        report["superseded" if rebuilding else "old_names"] = [path.name for path in stale]
    if report["ok"]:
        # What exactly passed, so a later change to any of it shows on the dashboard.
        report["checked"] = checked
        report["checked_sources"] = checked_sources
    if sent:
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
                  "reads as filler", "Cover letter runs")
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


def reads_as_copied(overlap: dict[str, Any] | None) -> str:
    """A sentence saying the resume uses too many of the posting's skill terms, or "" when it doesn't."""
    overlap = overlap or {}
    pct, covered = overlap.get("pct"), overlap.get("covered") or []
    if pct is not None and pct > OVERLAP_MAX and len(covered) + len(overlap.get("missing") or []) >= OVERLAP_MIN_TERMS:
        return f"The resume uses {pct}% of the posting's skill terms, which reads as copied from it."
    return ""
