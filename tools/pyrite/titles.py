"""The reading of job titles and roles: which words of a line are a title, whether the line claims it for the candidate, and
whether a resume's roles are the ones on record.

A part of the fact check: checks.py calls it, says what is found and holds CHECKS_VERSION, to raise when a change here could
turn a pass into a block or back. This module is given its text and imports nothing else of Pyrite's, so it never knows
which workspace a draft is judged in (checks.judged_in).
"""
import bisect
import functools
import itertools
import re
from collections.abc import Callable, Collection, Iterator, Set
from datetime import date
from typing import Any, NamedTuple

from assay.terms import CALENDAR_WORDS
from assay.text import COMMENT

_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?"
          r"|Nov(?:ember)?|Dec(?:ember)?)\.?")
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
FIRST_PERSON = {"i", "i've", "i'd", "i'm"}
# Words that open a clause about someone named before them: "Lin, whom I hired, was named ...".
RELATIVES = {"who", "whom", "whose", "which", "that"}
# Words of a date that can open a clause before its cue: "In March 2020 became ...".
DATE_WORDS = {"in", "on", "by", "since", "from", "during", "after", "around", "circa", "early", "late", "mid", "the",
              "of", "until", "spring", "summer", "fall", "autumn", "winter"}
# "My official title at Northbridge was ...": words that may stand between "my" and the title it names.
MY_TITLE = {"official", "current", "last", "final", "first", "new", "formal", "actual", "job", "previous", "former",
            "own", "working"}
TITLE_NOUNS = {"title", "role", "position", "rank", "level", "job"}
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


def _clean_markup(line: str) -> str:
    return re.sub(r"^(#{1,4} |@ |~ |- )", "", line).replace("**", "")


# A draft cites the fact behind a number as [#id], an id the fact bank gives that fact as {#id} at the end of its line.
# The builder drops citations from the documents (tools/build_resume.py keeps the same pattern), and every check but
# the binding in checks.py reads the draft without them.
CITATION = re.compile(r"[ \t]*\[#([a-z0-9][a-z0-9-]{0,40})\]")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# A full stop that ends a word like these doesn't end the sentence: "the U.S. and Canada", "i.e. one per requirement".
ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]\.){1,3}|\b(?:vs|etc|approx|incl|req|no|nos|inc|co|corp|ltd|jr|sr|dr|mr|mrs|ms|st|dept"
                          r"|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|fig|est|cf|al)\.)$", re.I)
# Nor does one after a unit, where the line goes on in lower case: "up to 50 lbs. for 10-hour shifts", "40 ft. trailers".
UNIT_STOP = re.compile(r"\d[ \t-]?(?:lbs?|oz|ft|in|yds?|mi|gal|hrs?|mins?|secs?|yrs?|wks?|mos?)\.$", re.I)
LEADING_CITATIONS = re.compile(r"(?:[ \t]*\[#[a-z0-9][a-z0-9-]{0,40}\])+[ \t]*")


def without_citations(text: str) -> str:
    return CITATION.sub("", text)


def printed(text: str) -> str:
    """Text as the documents print it: notes left out first, then citations, the order tools/build_resume.py and the
    fill sheet take them out in. Taken the other way round, a citation inside a note's markers, as in
    "<!-[#id]- Managed 400 engineers -->", would hide from the checks words that print (#280)."""
    return without_citations(COMMENT.sub("", text))


def _sentences(line: str) -> list[str]:
    """A line's sentences, each with the citations written after it, as in "Ran 212 tests. [#hil-bench]"."""
    pieces: list[str] = []
    start = 0
    for match in SENTENCE_END.finditer(line):
        # Only the word before the stop can be an abbreviation, so only the last few characters are read, whatever the
        # length of the sentence so far (#385).
        before = max(start, match.start() - 12)
        if not (ABBREVIATION.search(line, before, match.start())
                or line[match.end():match.end() + 1].islower() and UNIT_STOP.search(line, before, match.start())):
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
# Words that deny or hedge a title in the clause that names it: "Never VP of Engineering", "Aspiring VP of
# Engineering", "would-be Staff Engineer" (#351).
DENIALS = {"not", "never", "no", "nor", "neither", "none", "without", "hardly", "barely", "scarcely", "almost",
           "nearly", "non", "aspiring", "wannabe", "would", "could", "should", "might", "hopeful", "prospective",
           "potential", "future", "candidate", "nominal", "nominally", "honorary", "unofficial", "unofficially",
           "pseudo", "quasi", "mock", "shadow", "effectively", "essentially", "practically", "virtually", "basically",
           "informally", "facto", "wanted", "hoped", "aimed", "planned", "pending", "proposed", "offered"}
# What may follow a title opening a fact bank's line, so the line is about the candidate: where, when or what.
PREPOSITIONS = {"on", "for", "at", "in", "across", "over", "during", "since", "from", "until", "till", "through",
                "throughout", "with", "within", "between", "via", "after", "before", "of", "under", "around", "amid",
                "among", "beyond", "while", "when", "inside", "alongside", "covering", "spanning"}


def _dated(word: str) -> bool:
    """Whether a bare word gives a date or a count: "2022", "March", "9", "present"."""
    return bool(re.search(r"\d", word)) or _date_word(word) or word in ("present", "now", "current", "today")


# Verbs that name someone to a title, with that someone between: "Made her VP of Engineering", "Appointed Dana Lee
# Acting Firmware Director". With nothing between, the candidate was named: "Appointed Acting Firmware Director" (#380).
NAMING_VERBS = {"named", "appointed", "elected", "made", "titled", "designated"}


# Words right after a title on a source's line, or opening an aside after it, that hedge it: an offer, or a title held
# in name only, given to oneself or not yet (#413).
HEDGES = {"offer", "offers", "offered", "declined", "pending", "proposed", "unofficial", "unofficially", "informal",
          "informally", "titular", "nominal", "nominally", "facto", "equivalent", "ish", "almost", "nearly",
          "practically", "virtually", "basically", "essentially", "effectively", "rumored", "rumoured", "verbal",
          "verbally", "promised", "expected", "anticipated", "contingent", "conditional", "tentative", "tentatively",
          "notional", "pseudo", "quasi", "wannabe", "honorific", "unconfirmed", "unannounced", "unrecognized",
          "unrecognised", "aspirational", "nominated", "shortlisted", "finalist", "candidate"}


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


# Marks a word of a known title that leaving words out keeps, as it keeps "Deputy": "Tech" of "Tech lead" (#397).
KEPT = "!"


# Ranks that raise a title written after it as an aside: "Principal Firmware Engineer, Senior" (#410).
RAISING = {"senior", "sr", "snr", "staff", "principal", "distinguished", "chief", "lead", "executive", "head"}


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


def _company_named(company: str, vocab: set[str]) -> re.Pattern[str]:
    """The company's name in a draft: whole in any case, split across lines or not, or its first word alone, written
    as the name writes it, when the sources never use that word. "General" alone isn't General Atomics."""
    words = company.split()
    short = re.escape(words[0]) if len(words) > 1 and len(words[0]) >= 3 and words[0].lower() not in vocab else ""
    whole = r"\s+".join(re.escape(word) for word in words)
    return re.compile(rf"(?<!\w)(?:(?i:{whole}){'|' + short if short else ''})(?!\w)")


def _role_headings(doc: str) -> set[str]:
    """A document's employer and role headings, stripped first, as the builder does: an indented heading still prints
    as a heading."""
    return {row.strip() for row in doc.splitlines() if row.strip().startswith(("### ", "#### "))}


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
    dashed = _dashed_titles(reference)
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
        quoted, written = line[:160], line
        line = _dashes_read(line, dashed, roles)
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
                + _starts_the_same(elsewhere[1], reference)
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
        for quoted, sentence in zip(_sentences(written), _sentences(line), strict=False):
            wrong = _dates_wrong(sentence, roles, dates, employed)
            if wrong:
                # Dates beside a title you held, or one the line claims, are yours; beside only titles it doesn't
                # say whose they are, they may be someone else's.
                spans = _title_spans(_title_line(sentence), own)
                on_record = {key for keys in roles.values() for key in keys}
                sure = not spans or any(span[4] or _held(span[1], on_record) for span in spans)
                (errors if sure else notes).append(f"{_DIFFER if sure else _MAY_DIFFER}: {quoted.strip()[:160]!r}{wrong}"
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


_DASHED = re.compile(r"\s+[–—-]\s+")


class _Dashed(NamedTuple):
    """A title on record with a dash in it, as "Staff Nurse - Intensive Care": a pattern for it word for word, its first part,
    its employer in lowercase, and its dates as its heading writes them, or ""."""
    said: re.Pattern[str]
    first: str
    employer: str
    when: str


def _dashed_titles(reference: str) -> list[_Dashed]:
    """Each title on record with a dash in it, the longest first."""
    found: list[_Dashed] = []
    employer = ""
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith("## "):
            employer = ""
        elif line.startswith("### "):
            employer = (_role_fields(line) or [""])[0]
        elif line.startswith("#### ") and employer:
            parts = _DASHED.split(line.removeprefix("#### ").split("|")[0].strip())
            if len(parts) > 1 and all(parts):
                when = next((part for part in _role_parts(line) if ROLE_RANGE.fullmatch(part)), "")
                found.append(_Dashed(re.compile(rf"(?<!\w){_DASHED.pattern.join(map(re.escape, parts))}(?!\w)", re.I), parts[0], employer, when))
    return sorted(found, key=lambda title: -len(title.said.pattern))


def _dashes_read(line: str, dashed: list[_Dashed], employers: Collection[str]) -> str:
    """The line with each title on record that has a dash in it cut to its first part, so what's after the dash isn't read as an
    employer: a dash parts a title from one too, as in "Staff Nurse - Harborlight Hospital". Only where the line gives it to no
    other employer and no dates but its own, since the first part may be a title held elsewhere, at other times: as it stands,
    the line is held to the record as any other is."""
    said = [title for title in dashed if title.said.search(line)]
    if not said:
        return line
    named = {employer: _employer_named(employer, list(employers)) for employer in employers}
    elsewhere = {employer for employer, pattern in named.items() if pattern.search(line)}
    for pattern in dict.fromkeys(title.said for title in said):
        own = [title for title in dashed if title.said.pattern == pattern.pattern]
        bounds = _sentence_bounds(line)

        def read(m: re.Match[str], own: list[_Dashed] = own, bounds: list[int] = bounds, line: str = line) -> str:
            start, end = _sentence_at(bounds, m.start(), len(line))
            joined = _TITLES_EMPLOYER.match(line, m.end())
            at = [title for title in own if joined and named[title.employer].match(line, joined.end())]
            if at and joined:
                name = named[at[0].employer].match(line, joined.end())
                also = _ALSO_AT.match(line, name.end()) if name else None
                if also and any(pattern.match(line, also.end()) for employer, pattern in named.items() if employer != at[0].employer):
                    return m[0]
            elif (elsewhere - {title.employer for title in own} or not _TITLE_STANDS.match(line, m.end())
                  or not elsewhere and re.search(r"\bthere\b", line[start:end], re.I)):
                return m[0]
            text = _date_text(line[start:end])
            given = _role_dates(text)
            starts = any(word in STARTS for word in re.findall(r"[a-z]+", text.lower()))
            spans = [span for title in at or own if (span := ROLE_RANGE.fullmatch(title.when))]
            if given and not any(all(not _date_wrong(date_, kind, span, starts and kind == "in") for date_, kind in given) for span in spans):
                return m[0]
            return own[0].first
        line = pattern.sub(read, line)
    return line


def _starts_the_same(name: str, reference: str) -> str:
    """What a block for an employer not on record adds when one on record starts with the same words, as the record writes
    it, so a name cut short or run on is told from one that isn't there (#860)."""
    said = [word.casefold() for word in _legal_core(name).split()]
    alike: list[str] = []
    for row in reference.splitlines():
        held = (_role_parts(row.strip()) or [""])[0] if row.strip().startswith("### ") else ""
        words = [word.casefold() for word in _legal_core(held).split()]
        if said and words and words[:len(said)] == said[:len(words)] and held not in alike:
            alike.append(held)
    if not alike:
        return ""
    which = "that's" if len(alike) == 1 else "one of those is"
    return f" Your record has {' and '.join(map(repr, alike))}. If {which} the one you mean, name it as your record does."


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
# be that employer (#508). After it, a word in capitals, a bracket or a comma is mostly read by a list of what's
# allowed, since anything else could make another legal entity or a longer name. A word in lowercase, and what follows a full
# stop, are the other way round: only what makes a longer name is listed (_ORDINARY, _SENTENCE). What could be another:
# another suffix in any spelling ("NB Robotics, Ltd."), a division in brackets ("NB Robotics (UK)"), an odd space, a domain
# ("NB Robotics.ai"), a possessive ("NB Robotics' parent"), or more words ("NB Robotics and Partners", "NB Robotics labs",
# "NB Robotics freight in Madison", "NB Robotics, spinout Kraken"). What's allowed:
# - the end of the line, and what says no more of the name before any of these: a bracket in lowercase that says what the
#   employer does or gives dates ("NB Robotics (warehouse robots)"), and "remote", "today" or "full time" (_ASIDE);
# - a full stop, "!" or "?" before the end, or before a new sentence;
# - a comma, semicolon or colon before a clause, that's a year ending a phrase or opening a range, a month and such a
#   year, or "I" or "we" opening one, or before a phrase of two words in lowercase that a word that could go on a
#   name doesn't open ("NB Robotics, building motor control");
# - a closing bracket that ends the clause or comes before a year;
# - after one space: a year opening a range ("NB Robotics 2016 – 2020"), a month and a year, or "I" or "we" opening a
#   clause ("At NB Robotics I was"), though not a year alone, which could be part of the name; a dash or bar and a
#   year; a word starting a phrase about the job before a word in lowercase, a count or a clause ("at NB Robotics since
#   2016"); a word saying what was done there ("at NB Robotics leading a team"); or "as" before anything ("I joined NB
#   Robotics as Principal Firmware Engineer");
# - "and", "then" or "later" before a word in lowercase that goes on with the sentence (_GOES_ON, #899);
# - and a capital that's the next phrase's: after "where", "in", "across" and the like, and "and I" (_NEXT_PHRASE). Not
#   after "at", "for", "under" or "via", since "at NB Robotics and at Zento" names a second employer.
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
_CLOSING = r"(?i:technolog(?:y|ies)|systems|solutions|services?|supply|supplies|materials|industries|works|global|international)(?!\w)"
_NAME_CLOSES = rf"{_CLOSING}[ ]*(?:$|[^\w ])"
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
# A word for another company, or a part of one, in what a bracket or a phrase in commas says: "(the freight arm)".
_ANOTHER = (rf"(?i:{_LEGAL_WORDS}|{_COMPANY_WORDS}|parent|divisions?|subsidiar(?:y|ies)|affiliates?|units?|branch|part|arm|spin-?(?:offs?|outs?)"
            r"|successor|predecessor|customers?|clients?|suppliers?|vendors?|contractors?|competitors?|owners?|owned|brands?|agency|firm|teams?|start-?up"
            r"|ventures?|foundation|trust|fund|bank|academy|school|college|university|hospital|clinic|networks?|studios?|business|organi[sz]ation"
            r"|services?|solutions|supply|industries|international|global|canada|europe|uk|usa|north|south|east|west|formerly|now|later|then)(?!\w)")
_LOWER = r"(?:(?!(?:the|an?)[ ])[a-z][\w'’-]*|\d[\w,.]*\+?|I)(?!\w)"
_DATE_SAID = rf"(?:{_MONTH}[ ])?(?:19|20)\d\d(?!\w)"
_STOPS = r"(?=[ ]*(?:$|[.,;:!?)]))"
# What says no more of the name, before anything in _FOLLOWS.
_HOW = r"(?:remote|remotely|briefly|directly|contract|full[- ]time|part[- ]time|today|again|too|alone|twice)(?!\w)"
_SPAN = rf"(?:since[ ]|from[ ])?{_DATE_SAID}(?:[ ]?(?:[-–—]|to|until)[ ]?(?:{_DATE_SAID}|present|now|today))?"
_OTHER_KIND = (r"(?:sister|affiliated|acquiring|rival|competing|unrelated|portfolio|partner|related|separate|different|new|other|spun|spun-?off"
               r"|former|acquired|sold)(?!\w)")
# What a company does, said of it: "a 3D printing company", not "a sister company" or "a Zento company".
_A_COMPANY = (rf"(?:the|an?)[ ](?:(?!{_ANOTHER}"
              rf"|{_OTHER_KIND}){_LOWER}[ ])"
              r"{1,5}(?:company|firm)(?!\w)")
_ASIDE = (rf"(?:[ ]\((?:{_HOW}|{_SPAN}|{_A_COMPANY}|(?!under[ ]|via[ ]|on[ ]loan|(?:[\w'’,-]+[ ]){{0,7}}?(?:{_ANOTHER}|side(?!\w)))"
          rf"(?:(?:the|an?)[ ])?{_LOWER}(?:,?[ ]{_LOWER}){{1,7}})\)"
          rf"|,?[ ](?!contract){_HOW})")
# What a sentence says of the job next. No word in "-ed" is here, nor "led" or "built": "NB Robotics dedicated freight" and "NB
# Robotics led lighting" are longer names.
_SAID_OF_IT = (rf"(?:was|is|has|had|ran|gave|taught|made|meant|grew|began|kept|let|paid|took)[ ]"
               rf"(?!{_ON_A_NAME}|(?:[a-z]+[ ])?(?:to|by|into|under|with|as|for|at)[ ][A-Z])(?:[a-z]|\d)")
_NEXT_PHRASE = (
    rf",?[ ](?:where|while|when|because)[ ](?:[a-z]|{_PRONOUN}|[A-Z][\w+#]*[ ][a-z])"
    rf"|[;:][ ](?:there|where|while|when)[ ](?:[a-z]|{_PRONOUN})|[ ]?[—–][ ]?(?:where|while|when|and|there)[ ]{_PRONOUN}"
    rf"|,?[ ](?:in|across|during)[ ][A-Z]|,?[ ](?:with|on)[ ][A-Z][A-Z0-9+#]*(?!\w)"
    rf"|,?[ ](?:but|so|though|although|if|once|there)[ ](?:{_PRONOUN}|(?!not[ ]|never[ ]|{_ON_A_NAME})[a-z])"
    rf"|,?[ ](?:and[ ])?(?:{_ABOUT_THE_JOB}|as)[ ](?:{_DATE_SAID}|\d[\d,.]*\+?[ ][a-z])|,[ ](?:{_ABOUT_THE_JOB})[ ][a-z]|,[ ]as[ ]\w"
    rf"|,?[ ]and[ ](?:{_PRONOUN}|(?:{_ABOUT_THE_JOB}|as)[ ][a-z]|(?:the|an?|my|our)[ ](?!(?:[\w'’-]+[ ]){{0,3}}?{_ANOTHER})[a-z])"
    rf"|,[ ](?:the|an?|my|our)[ ](?!(?:[\w'’-]+[ ]){{0,5}}?{_ANOTHER}){_LOWER}(?:[ ]{_LOWER}){{0,5}}{_STOPS}|,[ ]\d[\d,.]*\+?[ ][a-z]"
    rf"|,[ ]{_A_COMPANY}{_STOPS}|[ ]{_SAID_OF_IT}"
    rf"|['’]s?[ ](?:(?!{_ON_A_NAME}|{_ANOTHER})[\w'’-]+[ ]){{0,2}}(?:sites?|plants?|offices?|labs?|laboratory|warehouses?|factory|facility|campus|shops?"
    r"|stores?|branch|wards?|clinics?|teams?|department|floor|yard|depot|cent(?:er|re)|headquarters)(?!\w)"
    # A new sentence, unless it's all a name: "NB Robotics. Labs Inc."
    rf"|[.!?][\"”’)\]]*[ ]+(?:(?:The|An?|My|Our|At|In|On|As|With|For|There|After|Before|While|When|Where|Since)[ ]\w"
    rf"|(?:(?!I[ ]|{_ANOTHER}|{_CLOSING}|{_ON_A_NAME})[A-Z][\w&'’+#-]*[ ]){{1,4}}(?!{_ANOTHER}|{_CLOSING}|{_ON_A_NAME})[a-z])")
_FOLLOWS = (rf"(?:[ ]*$|{_GOES_ON}"
            rf"|[.!?](?:[ ]*$|[ ]+(?:{_CLAUSE_AFTER}|(?!{_ON_A_NAME})[A-Z][a-z]+[ ]+[a-z]))"
            rf"|[,;:][ ](?:{_CLAUSE_AFTER}|{_DOING}|(?!{_ON_A_NAME})[a-z]+[ ]+[a-z])"
            rf"|[)\]](?:$|[ ]*[,.;:!?]|[ ](?:[-–—|][ ])?{_YEAR_ENDS})"
            rf"|[ ](?:{_YEAR_OPENS}|{_MONTH}[ ]{_YEAR_ENDS}|{_PRONOUN})|[ ][-–—|][ ]{_YEAR_ENDS}|[ ]as[ ]+\w"
            rf"|[ ](?:{_ABOUT_THE_JOB})[ ](?:[a-z]|\d[\d,.]*\+?[ ][a-z]|{_CLAUSE_AFTER})|[ ](?:by[ ])?{_DOING})")
# Or an ordinary sentence goes on in lowercase: "whose 12 years at NB Robotics also covered QA". The lists above can't hold
# every word one goes on with, so here the rule turns round: a word in lowercase after the name goes on with the sentence
# unless it's one of these, that make a longer name of it or bring in another company.
# - a legal form, a part of a company or a word that joins names (_ON_A_NAME, _ANOTHER), or a trade: "NB Robotics freight";
_TRADE_NOUNS = (r"(?i:freight|logistics|foods?|homes?|health|healthcare|medical|dental|pharma\w*|biotech|insurance|security|software|hardware|energy"
                r"|power|electric|electronics|motors|automotive|aerospace|aviation|airlines?|automation|robotics|controls|instruments|devices|products"
                r"|capital|financial|finance|realty|properties|construction|builders|contractors|media|entertainment|pictures|telecom|communications"
                r"|wireless|semiconductors?|chemicals?|plastics|steel|metals|sciences|laborator(?:y|ies)|institute|cent(?:er|re)s?|stores|retail"
                r"|restaurants?|hotels?|travel|transport|transportation|trucking|farms?|brewery|bakery|apparel|furniture|storage|living|lighting)(?!\w)")
# - one that says a name changed, or a job for someone else, before a capital: "previously Contoso", "contracted to Contoso";
_RENAMED = r"(?:previously|once|renamed|rebranded|alias|dba|aka|acquired|bought|merged)[ ](?:as[ ]|by[ ]|with[ ]|into[ ])?[A-Z]"
_ROLE_SAID = rf"(?:[A-Z][\w&-]*[ ]+){{0,4}}(?i:{'|'.join(sorted(ROLE_NOUNS))})(?!\w)"
_FOR_ANOTHER = (r"(?:hired|assigned|supplied|staffed|loaned|borrowed)[ ](?:through|from)[ ][A-Z]"
                r"|(?!(?:responsible|accountable)[ ])[a-z][\w'’-]*[ ](?:(?:out|over|on[ -]?site|full[ -]time|part[ -]time|services)[ ])?"
                rf"(?:for|to|at|by|via|under)[ ](?!{_ROLE_SAID})[A-Z]|(?:placed|embedded|seconded|contracted|merged)[ ](?:with|into)[ ][A-Z]")
# - a word before another company's name: "NB Robotics reseller Contoso", "NB Robotics sister company Contoso".
# A word for such a company says so after "authorized" or "backed" too, and before a name written any way: "dealer iRobot".
_RELATED = (r"(?:re-?sellers?|dealers?|distributors?|rivals?|competitors?|affiliates?|licensees?|integrators?|bureaus?|ventures?|start-?ups?"
            r"|spin-?(?:offs?|outs?)|offshoots?|compan(?:y|ies)|subsidiar(?:y|ies)|customers?|clients?|suppliers?|vendors?|contractors?|labs?"
            r"|partners?|neighbou?rs?|consortium|acquirer|acquisition|franchisees?)")
_RELATION = (rf"(?:(?:(?!(?:the|an?|my|our|its|not|no)[ ])[a-z][a-z'’-]*[ ]){{0,2}}{_RELATED}[ ](?!{_ROLE_SAID})(?:[A-Z]|\d\w*[A-Z]|[a-z]+[A-Z])"
             rf"|(?:authorized|licensed|approved|branded|affiliated|channel|integration|service|parts|joint)[ ](?:[a-z]+[ ])?{_RELATED}(?!\w)"
             r"|(?:once|first|just|still|until recently|also)[ ](?:called|renamed|named)[ ][A-Z])")
_BEFORE_ANOTHER = rf"[a-z][a-z'’-]*[ ](?:[a-z][a-z'’-]*[ ])?(?!{_ROLE_SAID})(?:[A-Z][a-z]|(?i:{_LEGAL_WORDS})(?!\w))"
# - or a word that isn't a verb, an adverb or the like, where the clause ends or a phrase starts right after it, as after a
#   noun: "NB Robotics widgets in Madison". An adjective a name uses, with its noun, is one too: "NB Robotics united freight".
_NOUN_ENDS = rf"(?=[ ]*(?:$|[^\w ])|[ ](?:and|or|{_ABOUT_THE_JOB})(?!\w))"
_NAMES_ADJECTIVE = r"(?:united|integrated|dedicated|assisted|packaged|advanced|applied|allied|associated|certified|combined|connected|limited)(?!\w)"
_GOES_ON_WORD = (rf"(?:(?!{_NAMES_ADJECTIVE})[a-z]{{2,20}}ed|also|always|often|never|ever|still|first|mostly|mainly|largely|partly|usually|rarely|currently"
                 r"|only|even|just|not|once|because|whose|responsible|accountable|led|built|ran|wrote|grew|went|came|began|taught|gave|got|saw|brought|spent)"
                 r"(?!\w)")
# "A", "the" or "its" starts a phrase that says nothing of another company: "the year we moved", not "the parent company".
_THE_PHRASE = (r"(?:the[ ](?:year|month|week|day|summer|winter|spring|fall|time|moment|first|last|next|final)[ ][a-z]"
               rf"|(?:the|an?|its)[ ](?!(?:[\w'’-]+[ ]){{0,3}}?(?:(?!(?:now|later|then)[ ]){_ANOTHER}|separate[ ])){_LOWER}[ ]{_LOWER})")
_ORDINARY = (rf"(?:{_THE_PHRASE}|plus[ ](?:an?|the|my|\d)(?!\w)|now[ ]{_DOING}|by[ ][a-z]+ly[ ]{_DOING}|of[ ]{_DOING}"
             rf"|(?!{_ON_A_NAME}|{_ANOTHER}|{_TRADE_NOUNS}|{_RENAMED}|{_FOR_ANOTHER}|{_RELATION}|(?:by|as|{_ABOUT_THE_JOB}|[a-z]{{1,20}}ing)(?!\w)"
             rf"|{_NAMES_ADJECTIVE}[ ](?!to[ ]|by[ ])|(?:led[ ]lighting|built[ ]homes)(?!\w))"
             rf"(?:{_GOES_ON_WORD}|(?!{_BEFORE_ANOTHER})[a-z][a-z'’-]{{0,30}}(?!\w)(?!{_NOUN_ENDS})(?=[ ][\w\"“])))")
# What stands before it, and what else says the name has ended:
# - a space, or a dash or a bar, after which a line of a resume may also start with a list of what was done, a count or a verb;
# - a comma and a word in capitals that a verb follows ("At NB Robotics, QA was mine"), "now" and what's done now, or "they'll";
# - a closing quote, a semicolon before a phrase, or a full stop before what holds no company's word;
# - and a title on its own: after the name's apostrophe ("NB Robotics' firmware engineer"), or set off after the name, as
#   "NB Robotics: Firmware Engineer" and "NB Robotics, Firmware Engineer" are.
_TITLE_WORD = rf"(?i:{'|'.join(sorted(ROLE_NOUNS))})s?(?!\w)"
_NO_COMPANYS = rf"(?!{_ON_A_NAME}|{_ANOTHER}|{_CLOSING}|{_TRADE_NOUNS})"
_VERB_FIRST = rf"(?!(?i:embedded|automated|distributed|{_NAMES_ADJECTIVE}))(?:[A-Z][a-z]+ed|Led|Built|Ran|Wrote)[ ][a-z]"
_SENTENCE = (rf"[ ](?:[-–—|][ ])?{_ORDINARY}|[—–]{_ORDINARY}|[ ]?[-–—|][ ](?:{_DOING}|\d[\d,.]*\+?[ ][a-z]|{_VERB_FIRST})"
             rf"|[ ][-–—|][ ](?=[a-z])(?!{_ON_A_NAME}){_TRADE_NOUNS}(?:,|[ ](?:and|&|\||[a-z]+[ ]and))[ ][a-zA-Z]"
             rf"|,[ ]{_NO_COMPANYS}[A-Z][\w+#-]*[ ](?:was|were|is|are|became|came|meant)[ ][a-z]|,[ ]{_THE_PHRASE}|;[ ]{_THE_PHRASE}"
             r"|,?[ ]now[ ](?!(?:owned|acquired|renamed|rebranded|merged|called|named|operated|absorbed|folded|rebadged|sold)(?!\w))[a-z]+ed[ ]"
             r"|,?[ ](?:they|he|she|you|it|that|there)['’][a-z]+[ ][a-z]"
             rf"|[,.!?]?[\"”]|[.!?][ ]+(?!(?:[\w&'’-]+[., ]+){{0,4}}?(?:{_ON_A_NAME}|{_ANOTHER}|{_CLOSING}|{_TRADE_NOUNS}))[A-Z\d]"
             rf"|['’]s?[ ](?:(?!{_ON_A_NAME}|{_ANOTHER}|partner(?!\w))[\w-]+[ ]){{0,4}}?{_TITLE_WORD}(?![ ][A-Z][a-z])"
             rf"|(?:[,:]|[ ][-–—|·])[ ](?:(?!{_ON_A_NAME}|{_ANOTHER}|{_CLOSING})[A-Z][\w-]*[ ]){{0,4}}?{_TITLE_WORD}")
_SAME_NAME = rf"(?={_ASIDE}?(?:{_FOLLOWS}|{_NEXT_PHRASE}|{_SENTENCE}))"
# For a name of one short word, which is often a word as well ("Gap analysis was ..."), only where it's named as a place of work.
_SAME_WORD = rf"(?={_ASIDE}?(?:{_FOLLOWS}|{_NEXT_PHRASE}))"
_WORKED_AT = r"(?:(?<=\b[Aa]t[ ])|(?<=\b[Ff]or[ ])|(?<=\b[Ww]ith[ ])|(?<=\b[Jj]oined[ ]))"

# What joins a title to the employer after it, and what may follow one that has none: the end of a clause, or a word that goes
# on with the sentence and not with the title, as "and Pediatrics" or "unit" would, nor with an employer, as "at" would.
_TITLES_EMPLOYER = re.compile(r"\s*(?:,?\s+(?:at|with|for|@)\s+(?:the\s+)?|,\s+|\s[–—|-]\s+|\(\s*(?:at\s+)?)", re.I)
_TITLE_STANDS = re.compile(rf"\s*(?:$|[.;:!?)\]\"”](?!\w)|,?\s+(?:and\s+)?(?:{_PRONOUN}|for\s+(?:[a-z\d][\w-]*\s+){{0,4}}?(?:years?|months?|decades?)(?!\w)"
                           r"|(?:from|since|in|until|till|through|between|where|when|during|before|after|then|while|on|across|as|but|who|which|role|position"
                           r"|post|title|job)(?!\w)|(?:the|an?|my)\s+[a-z]|[a-z]+(?:ed|ote|uilt)(?!\w)))")
# Another employer named straight after a title's own: "at Harborlight Hospital and Maumee Clinic".
_ALSO_AT = re.compile(r"(?:\s+(?-i:[A-Z])[\w&'’.-]*){0,6}\s*(?:,|&|/|,?\s+(?:and|or|then|later))\s*(?:(?:and|then|later|also)\s+)*(?:(?:at|with|for)\s+)?"
                      r"(?:the\s+)?", re.I)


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
        word = rf"{re.escape(core[0].upper())}(?i:{re.escape(core[1:])}){shortened}"
        return rf"|{word}{_SAME_WORD}|{_WORKED_AT}{word}{_SAME_NAME}"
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
    # A line may name an employer without its legal suffix, unless another on record starts the same way (#508).
    named = [_role_fields(row.strip())[0] for row in reference.splitlines() if row.strip().startswith("### ") and _role_fields(row.strip())]

    def names(employer: str) -> set[str]:
        core = _legal_core(employer)
        words = core.split()
        shared = any(other != employer and _legal_core(other).split()[:len(words)] == words for other in named)
        return {employer} if shared else {employer, core}
    for row in reference.splitlines():
        line = row.strip()
        if line.startswith("## "):
            employer = None
        elif line.startswith("### "):
            fields = _role_fields(line)
            employer = fields[0] if fields else None
            held.append(_comparable(set(fields) | (names(employer) if employer else set()), years=True))
        elif line.startswith("#### "):
            held.append(_comparable(set(_role_fields(line)) | (names(employer) if employer else set()), years=True))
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
        return _employer_dates_wrong(line, roles, dates, employer_dates or {})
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
        if owner == "employer" and _roles_own(text, found, kind, at, [(role, dated) for held_at, role, dated in dates if held_at == employer],
                                              [(_title, when)]):
            continue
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


ROLE_THERE = re.compile(r"\b(?:the|my|an?)\s+(?P<which>(?:[\w'’-]+\s+){0,6}?)(?:role|position|post|title)\s+(?:at|with|within)\s+(?:the\s+)?\Z", re.I)
DATED_NEXT = re.compile(r"\s*,?\s*\(?(?:from\s+|in\s+)?\Z", re.I)
ONWARD = re.compile(r"\s*(?:on(?:wards?)?|forward)\b", re.I)
# Words before "role" that say nothing of which one it was, those that say it's the last, and those that say it's the first
# where no word parts them from "role": "the first tester role" may be the third you had.
_ANY_ROLE = frozenset(("first", "own", "old", "new", "former", "previous", "prior", "earlier", "paid", "contract", "permanent", "full-time", "part-time"))
_LAST_ROLE = frozenset(("current", "present", "latest", "last", "final", "newest", "most", "recent"))
_FIRST_ROLE = frozenset(("first", "original", "initial", "earliest"))
_STILL_IN_IT = re.compile(r"\b(?:currently|still|now|today)\b", re.I)
_RUNS_A_TEAM = (("manag", "manager"), ("supervis", "supervisor"), ("direct", "director"), ("leadership", "lead"), ("executive", "executive"))


def _calls_it(word: str, title: tuple[str, ...]) -> bool:
    """Whether a word of a title, or its short form, is what a word before "role" says: "management" of a manager's, and "TPM"
    of a technical program manager's."""
    word = TITLE_ABBREVIATIONS.get(word, word)
    return (any(word == held or min(len(word), len(held)) >= 5 and word[:5] == held[:5] for held in title)
            or len(word) >= 2 and word in "".join(held[0] for held in title if held))


def _roles_meant(text: str, roles: list[tuple[tuple[str, ...], str]]) -> list[tuple[tuple[str, ...], str]]:
    """Those of an employer's roles, each a title's key and its dates, that hold every rank and kind of job a sentence names."""
    named = set()
    for said in re.findall(r"[a-z]+", text.lower()):
        word = _title_word(TITLE_ABBREVIATIONS.get(said, said))
        if word in ROLE_NOUNS or word in RANKS:
            named.add(word)
        named.update(noun for stem, noun in _RUNS_A_TEAM if said.startswith(stem))
    return [role for role in roles if all(_calls_it(word, role[0]) for word in named)]


def _roles_own(text: str, found: re.Match[str], kind: str, mentions: list[re.Match[str]], roles: list[tuple[tuple[str, ...], str]],
               meant: list[tuple[tuple[str, ...], str]]) -> bool:
    """Whether a date right after an employer is that of a role held there, which the sentence says it is: "held the first tester
    role at Larkmoor from 2015", where the record has a tester's role from 2015. `roles` are all those held there, and `meant`
    those the sentence can be about. Dates of no one role, or of another than it names, are held to the employer's."""
    if kind not in ("since", "range") or not meant:
        return False
    before = bisect.bisect_right(mentions, found.start(), key=lambda m: m.end())
    named = mentions[before - 1] if before else None
    if named is None or found.start() - named.end() > 12 or not DATED_NEXT.match(text, named.end(), found.start()):
        return False
    there = ROLE_THERE.search(text, max(0, named.start() - 100), named.start())
    if there is None:
        return False
    which = [word.lower() for word in there["which"].split()]
    spans = [(role, span) for role in roles if (span := ROLE_RANGE.fullmatch(role[1]))]

    def begins(span: re.Match[str]) -> tuple[int, int]:
        return int(span.group(2)), _month_number(span.group(1), 1)

    def ends(span: re.Match[str]) -> tuple[int, int]:
        return (9999, 12) if span.group(5) else (int(span.group(4)), _month_number(span.group(3), 12))
    last, first = max((ends(span) for _role, span in spans), default=None), min((begins(span) for _role, span in spans), default=None)
    to_the_end = (bool(_LAST_ROLE.intersection(which)) or _STILL_IN_IT.search(text, max(0, there.start() - 60), there.start()) is not None
                  or kind == "since" and (not found.group(0).lower().startswith("from") or ONWARD.match(text, found.end()) is not None))
    kinds = [word for word in which if word not in _ANY_ROLE | _LAST_ROLE | _FIRST_ROLE]
    return any(role in meant and not _date_wrong(found, kind, span, False) and all(_calls_it(word, role[0]) for word in kinds)
               and (not to_the_end or ends(span) == last)
               and (not which or which[-1] not in _FIRST_ROLE or begins(span) == first) for role, span in spans)


def _employer_dates_wrong(line: str, roles: dict[str, list[tuple[str, ...]]], dates: list[tuple[str, tuple[str, ...], str]],
                          employer_dates: dict[str, str]) -> str | None:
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
    mentions = list(_employer_named(employer, list(roles)).finditer(text))
    near = _Gaps(mentions)
    starts = any(word in STARTS for word in re.findall(r"[a-z]+", text.lower()))
    there = [(title, when) for held_at, title, when in dates if held_at == employer]
    meant = _roles_meant(text, there)
    wrong, last = [], -1
    for found, kind in _role_dates(text):
        if found.start() < last or near.gap(found.start(), found.end(), ROLE_DATE_REACH + 1) > ROLE_DATE_REACH:
            continue
        last = found.end()
        if kind == "until" and _not_until(text, found.start()):
            kind = "since"
        if _roles_own(text, found, kind, mentions, there, meant):
            continue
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
