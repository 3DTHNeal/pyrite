"""The fact checker: deterministic gates between a tailored draft and "ready to apply".

Errors block the draft. Warnings are shown on the dashboard for you to read.
The rules restate profile/facts.md: only claim what's there, keep numbers as
measured, never use anything on the do-not-use list.

The checks that know nothing about resumes are in the `assay` package beside this one. This module adds what's
particular to Pyrite: the workspace's files and [guard] rules, a resume's name line, contact line and roles, a letter's
date and requisition number, page limits, and which drafter built a document. titles.py reads the job titles and roles.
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
from assay.terms import WORD, borrowed_terms, known_term, named_terms, novel_terms, vocabulary
from assay.text import BLANK, COMMENT, PLACEHOLDER, disguises, matchable, set_aside

from . import aiusage, education, employer_forms, figures, nearby, score, ties, toolnames, units
from . import confirmed as confirmations
from .store import IS_EXAMPLE, ROOT, SENT_BUILD, SENT_FOLDER, UnreadableFile, refuse_guard, refuse_nuls, sent_copies, source_bytes, source_text, unreadable
from .titles import (
    _DIFFER,
    _IN_PARTS,
    _MAY_DIFFER,
    _MONTH,
    _PARTS_BETWEEN,
    _PLAIN_DENIAL,
    _TOKEN,
    _YEAR,
    CITATION,
    CLAUSE_END,
    CLAUSE_WORDS,
    DATE_WORDS,
    DENIALS,
    DETERMINERS,
    FIRST_PERSON,
    FISCAL_YEAR,
    GENERIC_ROLES,
    HEDGES,
    HELD_ANYWAY,
    IRREGULAR_VERBS,
    KEPT,
    KEPT_QUALIFIERS,
    MOVE_PARTICLES,
    MOVES,
    MY_TITLE,
    NAME_JOINERS,
    NAMING_VERBS,
    NUMBER_WORDS,
    ORDINARY_CAPS,
    ORDINARY_TITLES,
    OTHERS,
    PEOPLE,
    PERSON_NOUNS,
    PREPOSITIONS,
    PRONOUNS,
    RAISING,
    RANKS,
    RELATIVES,
    ROLE_NOUNS,
    ROLE_RANGE,
    ROLE_WORDS,
    SENTENCE_END,
    TITLE_ABBREVIATIONS,
    TITLE_NOUNS,
    TITLE_STOPS,
    VP_HEADS,
    _agent_noun,
    _article,
    _bare,
    _claims,
    _clause_tokens,
    _Clauses,
    _clean_markup,
    _company_named,
    _date_word,
    _dated,
    _describes,
    _employer_named,
    _fiscal,
    _held,
    _in_parts,
    _legal_core,
    _looks_denied,
    _month_number,
    _name_like,
    _no_one_else,
    _phrase_pattern,
    _plain_denial,
    _record_roles,
    _role_fields,
    _role_headings,
    _role_line,
    _role_noun,
    _role_parts,
    _role_word,
    _sentence_at,
    _sentence_bounds,
    _sentences,
    _spans,
    _title_field,
    _title_key,
    _title_line,
    _title_word,
    _verb_like,
    _Words,
    _written_word,
    printed,
    role_errors,
    without_citations,
)
from .util import company_key

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# A date alone on its line is a letter's date, which may be any day. A date inside a sentence is a claim like any other.
# Written any common way: November 15, 2026, Nov. 15th, 2026, 15 November 2026 or 2026-11-15.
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
# 26: a number is held to your sources by what it says, "$3.000.000" or "USD900K", and "35-percent" is 35% (assay
# 1.11, #285); an unsupported claim or a confidential figure is found however its percentage is written, "35 percent"
# or "35%" (#285); a job or an address over several lines of your sources backs a tie to its town (#951).
# 27: a letter may go on after a recorded employer's name without its Inc., "At Oak Logistics in Madison"; a longer company
# name still blocks, and so does what can't be told from one. Worth a look: a share or a multiple in words no source gives
# ("by more than half"), a job you've left spoken of as yours now, and a degree, a year, a school or honors your master
# resume doesn't have.
# The reason is said in short on the line itself too, so two branches that both raise this conflict when they merge,
# rather than sharing one number (#831). After changing this, run tools/seal_example_review.py.
CHECKS_VERSION = "28"  # 28: a bare yes, C++ with only C on record, a rough share and a legal status are worth a look
CHECKER_VERSION = f"{ASSAY_VERSION} + pyrite {CHECKS_VERSION}"
# The name the checker is kept under in a pass's record of its sources. It reads as a sentence where the dashboard
# lists what changed: "the assay changed after it passed".
CHECKER_KEY = "the assay"
# The month a pass was given in, kept with them: which jobs are over, what's still ahead and how long you've done a thing are all judged by the
# day, so a true draft goes out of date with nothing edited. It reads the same way there: "the month changed after it passed".
MONTH_KEY = "the month"
# What takes a pass back by itself, with nothing of yours changed, and is settled by checking again.
OF_THE_CHECK = frozenset({CHECKER_KEY, MONTH_KEY})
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
# In the sources, a title is the candidate's only where a line plainly says they held it (_owned, below). Words before
# a title that claim it there: "I was Staff Engineer", "Became Staff Engineer".
OWN_CUES = {"was", "is", "became", "become", "named", "been", "am", "appointed", "elected", "made", "remained", "stayed",
            "titled", "designated"}
# Words that can stand between the start of a clause and a cue without naming anyone else.
OWN_FILLERS = {"later", "then", "eventually", "soon", "also", "subsequently", "since", "was", "been", "have", "had",
               "has", "got", "get", "being", "now", "once", "first", "finally", "officially", "formally", "quickly"}
# Words before "I" that leave it the subject of what follows: "In 2022 I became", "After the reorganization, I was".
BEFORE_I = {"and", "then", "so", "when", "after", "once", "until", "since", "before", "while", "because", "but",
            "eventually", "later", "soon", "finally", "there"}
# "Held the title of Acting Firmware Director": verbs that hold a title named after "the title of".
HOLDS = {"held", "had", "hold", "holds", "holding", "given", "granted", "earned", "took", "assumed", "received",
         "carried", "got", "gained", "bore", "promoted"}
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
    prints[CHECKER_KEY], prints[MONTH_KEY] = CHECKER_VERSION, this_month()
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


# Each place a text says what a pattern under [guard] looks for, a percentage being the same however it's written. Every check
# that reads those patterns in a text finds them so, or one would let by what another blocks (#285).
mentions = claims.mentions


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


FACTS_FILE = "profile/facts.md"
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
    # A figure written so that its digits say something else was blocked for them, or for a USD as a term. Now that it's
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
    warnings += decade_warnings([line for line in lines if line not in exempt], matchable(record or ""), _without_terms(sources, cfg), label, today)
    if record:
        warnings += still_there_warnings([row for row in cited_text.splitlines() if without_citations(row).strip() not in exempt],
                                         matchable(record), label, set_aside_text, today)
        warnings += education_warnings([row for row in cited_text.splitlines() if without_citations(row).strip() not in exempt],
                                       matchable(record), sources, label, set_aside_text)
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
    # A number is judged above with its scale, so the K of 1.4K isn't read again as a term of its own, nor the USD of USD3M.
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
    if record and kind != "resume":
        # What's blocked, a name or a figure, is said once, as on a resume.
        invented = number_findings(measured, known_numbers) if numbers_found else []
        judged = [*guard["unsupported"], *(pattern for pattern, _where in blocked),
                  *(rf"(?<!\w){re.escape(said)}(?!\w)" for said in (*novel, *borrowed, *(found.text.strip() for found in invented)))]
        warnings += unfound_warnings([row for row in claimed_text.splitlines() if row.strip() not in exempt], _without_terms(sources, cfg), label,
                                         judged, set_aside_text, warnings)
    warnings += tool_warnings(body, sources, "" if kind == "letter" else f"{posting}\n{written_from}", label, [*novel, *denied_terms, *borrowed, *employer_at])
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


# Words that, with the candidate named in the same sentence, say a title was theirs too: "and I did too" (#397).
SELF_TOO = {"too", "likewise", "also", "both", "well", "included", "including", "either"}


# After a denied title and "but", a place or time it was held at instead: "but at Globex Automation", "but here",
# "but I was later", "but in 2021" (#399).
HELD_ELSEWHERE = re.compile(
    rf"\s*(?:,\s*)?(?:(?:I|[Ii]t)\s+(?:was|became|did)\s+)?(?:only\s+|just\s+)?(?:at\s+(?:[A-Z]|another|a\s+different|the\s+next)|"
    rf"in\s+(?:[A-Z]|{_YEAR}|the\s+next|another|my\s+next|a\s+later)|by\s+{_YEAR}|from\s+{_YEAR}|after\s+|before\s+|"
    rf"since\b|until\b|here\b|there\b|later\b|then\b|now\b|afterwards?\b|elsewhere\b|eventually\b|soon\b|today\b)")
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
# Capitalized words a title may open with on a line of its own, beside those of the titles on record: a capital that
# opens a line may be any word's, so "Wannabe VP of Engineering" approves nothing.
QUALIFIERS = {"acting", "interim", "deputy", "assistant", "associate", "vice", "executive", "founding", "managing",
              "general", "technical", "head", "global", "regional", "area", "group", "corporate", "senior", "junior"}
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
            # Nor for one that's word for word a source's own, as "Lifted up to 50 lbs." is.
            self.judged[kind, value] = _shares(self.whole, held) if self.whole else kind != "amount" or any(
                _as_said(self.sentence) == _as_said(said) for said, _stems in held)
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


def _as_said(sentence: str) -> str:
    """A sentence as compared word for word: without its bullet, bold, citations, capitals or full stop."""
    return " ".join(re.sub(r"^[\s>*+-]*|\*\*", "", without_citations(sentence)).rstrip(" .;:!?").split()).casefold()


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
    return figures.given(f"{sources}\n{IN_WORDS.sub(digits, sources)}", IN_DATE)


@functools.lru_cache(maxsize=16)
def _figures_by_sentence(sources: str) -> tuple[tuple[str, figures.Given], ...]:
    """Each sentence of the sources with the figures it gives."""
    return tuple((sentence, _figures_given(sentence)) for sentence, _evidence in _sentences_given(sources))


# An employer named as the place something was done, "cut scrap at Contoso Foods by a third", which says nothing of what was measured.
_AT_A_NAME = re.compile(r"\bat\s+(?:the\s+)?[A-Z][\w&.'’-]*(?:\s+[A-Z][\w&.'’-]*)*")


def _share_lines(figure: figures.Figure, sources: str) -> list[str]:
    """The lines of the sources that give the amount of a share, or one that makes "nearly", "about" or "more than" it true, of anything,
    those with the amount itself first."""
    def gives(given: figures.Given) -> bool:
        return figures.holds(given, figure) or figures.about(given, figure)
    found = [(said, given) for said, given in _figures_by_sentence(sources) if gives(given)] if gives(_figures_given(sources)) else []
    return [said for said, _given in sorted(found, key=lambda one: not figures.holds(one[1], figure))]


def _roughly_given(figure: figures.Figure, row: str, sources: str, quotes: list[str]) -> bool:
    """Whether one of `quotes`, the lines that give a share, gives it for what the row says it of: "cut overshoot by more than half"
    where they have overshoot down 55%. That something was cut by a third says nothing of anything else."""
    def bare(text: str) -> str:
        return _AT_A_NAME.sub(lambda m: " " * len(m[0]), text)

    def measured(said: str) -> str:
        """What a line says of its own share: the clause that gives it, less that it changed and where. Two cuts are no more alike for that."""
        for part in (*(clause for clause in MEASURE_BREAK.split(said) if _share_lines(figure, clause)), said):
            named = re.sub(rf"\b(?:{MEASURE_CHANGED.pattern})\b", " ", bare(part), flags=re.I)
            for left in (MEASURED_AT.sub(" ", named), named):
                if _measure_stems(_MEASURE_WORD.findall(left)):
                    return left
        return said
    start = max(0, figure.start - MEASURE_REACH)
    around, end = bare(row[start:figure.end + MEASURE_REACH]), figure.end - start
    return bool(quotes) and _of_the_same(around, figure.start - start, end, "", tuple(map(measured, quotes)), sources)


@functools.lru_cache(maxsize=16)
def _numbers_given(sources: str) -> NumberEvidence:
    """The numbers the sources give, as the assay holds a draft's to them."""
    return number_evidence(sources)


def figure_warnings(body: str, sources: str, label: str) -> tuple[list[str], str]:
    """A warning for each figure of a draft that the assay reads past, such as "twentyfold", "x8" or "2/3", and that no source
    gives in any form (#285), and the body with every such figure blanked, given or not, so count_warnings doesn't ask about
    its digits as counts. Blocking one is the assay's, and what it learns to read isn't found here: a "7_000"
    that your sources give is asked about as any other number is."""
    warnings: list[str] = []
    rows = body.split("\n")
    for i, row in enumerate(rows):
        if row.lstrip().startswith(("#", "@ ")):
            continue
        found = figures.unread(row)
        for figure in found:
            quotes = _share_lines(figure, sources) if figure.kind == figures.SHARE else []
            if not (_roughly_given(figure, row, sources, quotes) if figure.kind == figures.SHARE else figures.holds(_figures_given(sources), figure)):
                sentence = next((said for said in _sentences(row) if row[figure.start:figure.end] in said), row)
                quoted = " ".join(_BULLET.sub("", sentence, count=1).replace("\u2044", "/").split())[:160]
                other = f"it for that. They have it for something else: {quotes[0][:LIMIT_QUOTE]!r}" if quotes and not figure.rough else "that"
                warnings.append(f"{label} gives {figure.said}, {figure.read()}, in {quoted!r}, and no line of your sources gives {other}. "
                                "If it's true, add it to your fact bank; if not, change the line.")
        for q in figures.respelled(row):
            if _gives(_numbers_given(sources), q):  # So "9.000" is asked about as 9,000, and not as 9.
                row = f"{row[:q.start]}{figures.plainly(q)}{row[q.end:]}"
        rows[i] = figures.blanked(row, ((figure.start, figure.end) for figure in found))
    return list(dict.fromkeys(warnings)), "\n".join(rows)


# As the check read a number before it read "$3.000.000" or "USD900K" by what it says: by its digits alone.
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
    """Whether evidence gives a number, "9.000" only as 9,000."""
    return q.also in evidence.numbers if q.also else number_held(evidence, q)


def figures_elsewhere(body: str, sources: str, label: str, terms: Callable[[str], list[str]] | None = None) -> list[Elsewhere]:
    """Each number that's read by what it says and not by its digits, such as "$3.000.000" or "USD900K", that the sources give
    in some form but not for what the draft says it of. Read by its digits it was blocked, most often, and the same figure for
    something else is no reason to let it by: "Shipped 17.000 robots" isn't in "17,000 crates" (#285). `terms` gives the terms a text
    would be blocked for, in a document that is. Where it can't be told what a figure is of, it's taken to be of something else."""
    found: list[Elsewhere] = []
    given = _numbers_given(sources)
    told: dict[tuple[str, str, str], tuple[str, ...]] = {}
    for i, row in enumerate(body.split("\n")):
        # "9.000" is 9,000 here only where they give that. Where they give a 9 alone, figure_warnings has it.
        written = [q for q in figures.respelled(row) if _gives(given, q)]
        if not written:
            continue
        digits = number_quantities(row, _BY_DIGITS)
        held = _digits_given(sources)
        unheld = [q for q in digits if not number_held(held, q, _BY_DIGITS)]
        for q in written:
            quotes = told.get((q.kind, q.value, q.also))
            if quotes is None:
                quotes = told[q.kind, q.value, q.also] = tuple(said for said, evidence in _sentences_given(sources) if _gives(evidence, q))
            start, end = max(0, q.start - MEASURE_REACH), q.end + MEASURE_REACH
            around, at = row[start:end], q.start - start
            for sentence in _sentences(around):
                begins = around.find(sentence)
                if begins <= at < begins + len(sentence):
                    around, at = sentence, at - begins
                    break
            to = at + len(q.text)
            if _of_the_same(around, at, to, "" if q.kind == figures.MULTIPLE else figures.plainly(q), quotes, sources):
                continue
            blocks = any(other.start < q.end and q.start < other.end for other in unheld)
            if not blocks and terms:
                others = [other for other in written if (other.start, other.end) != (q.start, q.end)]  # Or one hides behind the same again.
                near = [(other.start - start, other.end - start) for other in digits + others if start <= other.start and other.end <= end]
                left = figures.blanked(row[start:end], near)
                blocks = bool(set(terms(_clean_markup(left))) - set(terms(_clean_markup(figures.blanked(left, [(q.start - start, q.end - start)])))))
            line = " ".join(_BULLET.sub("", around, count=1).replace("\u2044", "/").split())[:160]
            only = ", ".join(map(repr, _distinct_quotes([_quoted_at(said, q.value) for said in _nearest(around, quotes)])[:3]))
            as_read = figures.plainly(q).strip()
            told_as = f": {only}" if only else ""
            found.append(Elsewhere(i, q.start, q.end, f"{label} gives {q.text}, or {as_read}, in {line!r}, but your sources give that only for something "
                                   f"else{told_as}. If the line is true, add it to your fact bank; if not, change the line.", blocks))
    return found


def _of_the_same(sentence: str, start: int, end: int, read: str, quotes: tuple[str, ...], sources: str) -> bool:
    """Whether one of these source sentences, which all give the figure at sentence[start:end], gives it for what the sentence
    does. `read` is the figure as it's written most often, or "" for a multiple. It's told by the noun it counts and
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

    # A term from the posting alone is a requirement, not something you can claim. A figure is judged above, so the USD of USD3M is none.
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


# Words that say you still work at the employer named right after them, or right before. Each is read near the name and in the
# first person: "the bench I built there is still in use" says nothing of you, and "I still use what I learned at" isn't work.
_NOW = r"(?:currently|still|now|presently)"
_OF_YOU = re.compile(r"\b(?:I|[Mm]y|me)\b")
_WORDS_TO = r"(?P<what>(?:[\w'’&/+#.-]+,?\s+){0,12}?)(?:at|for|with|by)\s+(?:the\s+)?$"
_I_NOW = re.compile(rf"\bI(?P<am>['’]m|\s+am)?\s+(?:also\s+)?{_NOW}\s+{_WORDS_TO}")
_I_WORK = re.compile(r"\bI\s+work\s+(?P<what>(?:[\w'’&/+#.-]+\s+){0,8}?)(?:at|for)\s+(?:the\s+)?$")
_I_AM = re.compile(rf"\bI(?:['’]m|\s+am)\s+{_WORDS_TO}")
_ENDS_IN_A_TITLE = re.compile(rf"\b(?:{'|'.join(sorted(ROLE_NOUNS))})(?:\s+(?:of|for)(?:\s+[\w&'’-]+){{1,3}})?\s*$", re.I)
_I_HAVE = re.compile(r"\bI(?:['’]ve|\s+have)\s+(?:been(?!\s+(?!working|leading|running|managing|serving|heading|directing|teaching)\w+ing\b)|worked|served"
                     rf"|led|managed|run|headed|held|directed|supervised|taught)\s+{_WORDS_TO}")
_SINCE = rf"\bsince\s+(?:(?:early|mid|late)[- ])?(?:{_MONTH}\s+)?(?:19|20)\d\d\b"
_SINCE_AFTER = re.compile(rf"(?:,|(?!\s+\S+ing\b|\s+(?:that|which|where|who|and)\b)\s+[\w'’-]+){{0,5}}?\s+{_SINCE}", re.I)
_SINCE_OPENS = re.compile(rf"^\W*{_SINCE},?\s+(?=I\b)", re.I)
_AT_IT = re.compile(r"(?:^|[,;:]\s|\b(?:and|but)\s)\W*(?:at|with)\s+(?:the\s+)?$", re.I)
_THEN_I_NOW = re.compile(rf",?\s+I(?P<am>['’]m|\s+am)?\s+{_NOW}\s+(?P<what>[\w'’-]+)")
_MY_JOB = r"\bmy\s+(?:current|present)\s+(?:employer|company|workplace|role|job|position|post|title|team|work|manager)\b"
_MY_POST = re.compile(_MY_JOB.replace("|work", ""), re.I)
_MINE_NOW = re.compile(rf"{_MY_JOB}(?P<what>(?:,?\s+[\w'’&/+#.-]+){{0,10}}?),?\s+$", re.I)
_IS_MINE_NOW = re.compile(rf"(?:,|\s+is)\s+{_MY_JOB}", re.I)
# What makes it something other than a job held there now: a clause of its own, one that's over, or no work.
_NOT_NOW = re.compile(r"\b(?:I|that|which|who|whom|what|where|when|while|after|before|since|from|left|leaving|no|not|never|longer|former|formerly|ex|was"
                      r"|were|until|like|unlike|than|years?|recently|previously|built|made|written|started|learned|retired|grew)\b", re.I)
_NOT_WORK = re.compile(r"\s*(?:\w+ed|had|was|were|did|led|ran|held|kept|built|wrote|taught|keep|talk|speak|think|use|hear|miss|meet|volunteer|mentor|consult"
                       r"|advise|look|search|apply|live|reside|seek|remember|believe|feel|know|hope|want|have|see|carry|admire|value|draw|rely|wish|get|love|enjoy|stay"
                       r"|understand|reali[sz]e|recogni[sz]e|credit|thank|owe|compare|plan|intend|collaborate|count|stand)\b", re.I)
_NOT_AT_WORK = re.compile(r"\s*(?:looking|searching|seeking|applying|studying|pursuing|learning|taking|moving|based|living|considering|preparing|between"
                          r"|available|open|interested|unemployed|out|proud|grateful|thankful|happy|glad|sorry|friends|best|known|ready|in|on|consulting|volunteering"
                          r"|in\s+touch|talking|speaking|friendly)\b", re.I)

# What you're said to do, right after "I". An employer you left beside a verb that isn't in the past says you're still there, whatever
# the verb, so the list to keep is of the irregular pasts, which ends.
_ADVERB = r"(?:\w+ly|also|still|now|then|today|later|first|often|always|once|just|both|even|already|daily)"
_I_DO = re.compile(rf"\b(?:I(?P<short>['’](?:m|ve|d|ll))?)(?:,?\s+{_ADVERB})*,?\s+(?P<verb>[a-z][\w'’-]*)")
_IRREGULAR_PAST = frozenset({
    *PAST, "was", "were", "had", "been", "came", "went", "gone", "saw", "seen", "set", "put", "cut", "let", "hit", "read", "quit", "split", "spread", "cast",
    "beat", "shut", "cost", "bid", "left", "felt", "met", "knew", "known", "thought", "learnt", "spent", "sent", "lent", "bent", "dealt", "meant", "sat",
    "stood", "understood", "told", "paid", "laid", "said", "heard", "lost", "shot", "caught", "fought", "sought", "stuck", "struck", "swung", "hung", "dug",
    "spun", "sank", "sang", "rang", "rose", "arose", "flew", "threw", "drew", "blew", "broke", "broken", "woke", "froze", "stole", "wore", "tore", "swore",
    "bore", "forgot", "undertook", "undid", "redid", "rewrote", "rewritten", "rebuilt", "reran", "remade", "retaught", "resold", "withdrew", "overcame",
    "became", "foresaw", "mistook", "retook", "shook", "strove", "wove", "wound", "bound", "ground", "slept", "swept", "crept", "leapt", "burnt", "lit",
    "fed", "fled", "bred", "slid", "hid", "rode", "ate", "fell", "fallen", "upheld", "withheld", "outran", "outgrew", "overran", "underwent", "clung",
    "sprang", "shrank", "drank", "swam", "misled", "offset", "reset", "broadcast", "forecast", "typeset", "fit", "oversold", "outsold", "underwrote", "cowrote",
    "coled", "co-led", "co-wrote", "co-ran", "co-built", "re-ran", "re-built", "re-wrote", "hand-built"})
# A verb that says what you might do, or did, and none that's work: what you think, want, bring or owe.
_MIGHT = frozenset({"would", "could", "should", "might", "may", "can", "will", "shall", "must", "cannot", "can't", "do", "don't", "did", "didn't",
                    "won't", "wouldn't", "couldn't", "never", "not", "no", "haven't", "hadn't", "have", "ever"})
_NO_JOB = re.compile(r"(?:keep\s+(?:in|up)|stay|talk|speak|think|hear|miss|meet|look|search|apply|live|reside|seek|remember|believe|feel|know|hope|"
                     r"want|see|admire|value|rely|wish|love|enjoy|like|understand|reali[sz]e|recogni[sz]e|credit|thank|owe|compare|plan|intend|count|bring|offer|draw|need|"
                     r"regret|appreciate|respect|recommend|refer|mention|describe|list|include|cite|attach|welcome|trust|find|consider|ask|say|tell|"
                     r"mean|care|carry)\b", re.I)
_SURE_THAT = re.compile(r"\s*(?!\w+ing\b)[\w'’-]+\s+(?:that|the|this|my|your|our)\b")  # "I am confident the bench work at ... fits".
_AT_THE_NAME = re.compile(r"(?:(?:\b(?:at|for|with|by|in|of)|^)\s+(?:the\s+)?|\bthe\s+|^\s*)$", re.I)
_OPENS_WITH_IT = re.compile(r"(?:^|[,;:—–]\s*|\s(?:and|but)\s+)\W*(?P<lead>(?:[\w'’&/+#.-]+\s+){0,10}?)(?:at|with|for|in|of)\s+(?:the\s+)?$", re.I)
_THEN_I = re.compile(rf",?\s+(?:{_ADVERB},?\s+)?(?=I\b)")
_WHERE_I = re.compile(r",?\s+where\s+(?=I\b)")
_AND_NOW = re.compile(r"\b(?:and|but|then),?\s+(?:I\s+)?(?:now|currently|today)\s+(?P<verb>[a-z][\w'’-]*)")
# The same with no "I", as a resume's summary has it: "Principal engineer currently leading ... at", "Currently Principal Engineer at".
_NOW_NOBODY = re.compile(r"(?P<who>(?:^|[,;:—–]|\b(?:and|but))[^,;:—–]{0,80}?)(?P<now>\b(?:currently|presently|now|today)\b|(?=\b\w+ing\b))\s*"
                         r"(?P<what>(?:[\w'’&/+#.-]+,?\s+){0,12}?)(?:at|for|with)\s+(?:the\s+)?$", re.I)


def _past(verb: str) -> bool:
    """Whether a verb is in the past: one of the irregular, or one that ends as the rest do, which "need" and "succeed" don't."""
    verb = verb.lower()
    return verb in _IRREGULAR_PAST or verb.endswith(("'d", "’d")) or (
        verb.endswith("ed") and (not verb.endswith("eed") or verb in ("agreed", "freed", "guaranteed")) and verb != "embed")


# Once every job on record is over, work said as going on now, whoever it's for. "I write firmware" says what you do for a living, so a verb
# by itself has to come with "currently" or with the people or places it's done with: "I lead a team of 7", "who runs two offices".
_GOING_ON = r"(?:currently|presently|now|today|at\s+present|these\s+days)"
_HAS_NOW = re.compile(rf"\b{_GOING_ON}\b", re.I)
_ONES_OWN = r"(?:\d+|an?|the|two|three|four|five|six|seven|eight|nine|ten|twelve|twenty|several|my|our)"
_WITH_PEOPLE = re.compile(rf"\b{_ONES_OWN}\s+(?:[\w'’&-]+\s+){{0,3}}?(?:teams?|staff|crews?|people|employees|direct\s+reports|reports|departments?|offices|"
                          rf"stores|sites|locations|clinics|shifts?|units|{'|'.join(sorted(ROLE_NOUNS))})s?\b", re.I)
_AN_ACT = (r"(?!(?:writing|reaching|hoping|returning|relocating|planning|training|enrolled|getting|going|willing|starting|"
           r"working\s+(?:toward|on\s+(?:my|an?)\b)|volunteering|coaching\s+my|caring|raising|finishing|completing|certified|licensed|able|eager|excited|free|ready)\b)")
_GOES_ON = re.compile(rf"(?:^|[,;:—–(]|\b(?:and|but|who|who['’]s|who\s+is|am|I['’]m|manager|engineer))\W*{_GOING_ON},?\s+{_AN_ACT}(?P<what>"
                      r"\w+ing\b(?:\s+\S+){0,6}|(?:employed|responsible|in\s+charge)\b)", re.I)
_WHO_DOES = re.compile(r"\bwho\s+(?:\w+ly\s+)?(?P<verb>[a-z]+s)\b(?P<rest>[^.;:]{0,80})")
_MY_TEAM = re.compile(rf"\b[Mm]y\s+(?:team|staff|crew)(?:\s+of\s+\w+)?\s+(?:{_GOING_ON}\s+)?(?P<verb>[a-z]+s)\b")


# Family, friends and what's done for no pay.
_AT_HOME = re.compile(r"\b(?:parents?|mother|father|mom|dad|brothers?|sisters?|uncle|aunt|cousins?|grand\w+|kids?|child(?:ren)?|sons?|daughters?|wife|"
                      r"husband|partner['’]s|"
                      r"family|friends?|neighbou?r\w*|church|volunteer\w*|hobby|weekends?|at\s+home|(?:in|at|through|during)\s+(?:high\s+school|"
                      r"school|college))\b", re.I)
# Leading people, or answering for a place, which is a job whatever the trade.
_LEADS = re.compile(r"\b(?:lead|manag|runn?|supervis|direct|overs[ae]e|head|own|employed|responsible|in\s+charge)", re.I)
_ITS_WAY = re.compile(r"\b(?:best|well|better|the\s+(?:same\s+)?way|by\s+\w+ing|by\s+example)\b", re.I)
# What's done beside a job: "I coach a youth soccer team", "I write code on weekends".
_BESIDE_A_JOB = re.compile(rf"{_AT_HOME.pattern}|\b(?:youth|teen\w*|soccer|football|baseball|softball|basketball|hockey|little\s+league|league|"
                           rf"scouts?|clubs?|choir|band|troops?|"
                           r"shelter|pantry|food\s+(?:bank|drive)|charity|open[- ]source|meet-?ups?|(?:satur|sun)days?|evenings|condo|household|"
                           r"side\s+projects?|for\s+fun)\b", re.I)


def _works_now(said: str, record: str) -> bool:
    """Whether a sentence says you're at work now, with nobody named that it's for: leading people, or what your record has you doing."""
    if _BESIDE_A_JOB.search(said):
        return False
    held = _roots_on_record(_fact_rows(record))

    def a_job(did: str) -> bool:
        return not _ITS_WAY.search(did) and (bool(_LEADS.match(did)) or len((_said_roots(did) - _MADE_ROOTS) & held) > 1)
    if any(not _NOT_AT_WORK.match(m["what"]) and a_job(m["what"]) for m in _GOES_ON.finditer(said)):
        return True
    for m in _MY_TEAM.finditer(said):
        if m["verb"] not in ("was", "has", "always", "says", "plus") and not _past(m["verb"]):
            return True
    for m in _WHO_DOES.finditer(said):
        if m["verb"] not in ("was", "has", "is", "always") and _WITH_PEOPLE.match(m["rest"].strip()) and a_job(m["verb"] + m["rest"]):
            return True
    for m in _I_DO.finditer(said):
        rest = re.split(r"[.;:]|,?\s+(?:but|because|since|so|when|while|after|if|and\s+I|where|as)\b", said[m.end():m.end() + 120])[0]
        now = bool(_HAS_NOW.search(m[0]) or _HAS_NOW.search(rest))
        if m["short"] in ("'m", "’m") or m["verb"] == "am":
            what = re.sub(rf"^\s*(?:{_GOING_ON},?\s+)?", "", f"{m['verb']} {rest.strip()}" if m["short"] else rest)
            act = re.match(rf"{_AN_ACT}\w+ing\b", what, re.I)
            if (act and (now or _WITH_PEOPLE.search(what)) and not _NOT_AT_WORK.match(what) and not _past(what.split()[0]) and a_job(what)
                    or now and re.match(r"(?:an?|the)\s+(?!former)", what) and _ENDS_IN_A_TITLE.search(what)):
                return True
        # "I make the team faster" is no job, and "I lead the team" is.
        elif _does_now(m, "") and not _NOT_WORK.match(m["verb"]) and m["verb"] != "hold" and (
                m["verb"] == "work" and re.match(r"\s+(?:full|part)[- ]time\b", rest) or a_job(m["verb"] + rest) and (
                    now or _WITH_PEOPLE.match(rest.strip()) and (not re.match(r"\s*the\b", rest) or _LEADS.match(m["verb"])))):
            return True
    return False


def _of_then(what: str) -> bool:
    """Whether the words from a verb to an employer's name are of something past, or of what isn't your place there."""
    words = re.findall(r"[\w'’-]+", what)
    return bool(_NOT_NOW.search(what) or re.search(r"\bmy\b|[;:]", what, re.I) or any(word.lower() in _IRREGULAR_PAST for word in words)
                or len(words) > 1 and words[-1].lower() in ("at", "by", "for", "with", "in") and _past(words[-2]))


def _does_now(found: re.Match[str], what: str) -> bool:
    """Whether "I" and its verb say what you do now, with `what` between them and an employer's name."""
    verb, short = found["verb"], found["short"] or ""
    if short[1:] in ("ve", "d", "ll") or verb in _MIGHT:
        return False
    if short or verb == "am":
        what = f"{verb} {what}" if short else what
        first = re.match(r"\s*(?P<first>[\w'’-]*)(?P<to>\s+to\b)?", what)
        if (_NOT_AT_WORK.match(what) or first is None or first["to"] or _SURE_THAT.match(what)
                or _past(first["first"]) and first["first"] not in ("employed", "based")):
            return False
        return not _of_then(re.sub(r"^\s*(?:employed|based)\b", "", what))
    return not _past(verb) and not _NO_JOB.match(f"{verb} {what.strip()}") and not _of_then(what)


def _beside_the_name(before: str, after: str) -> bool:
    """Whether the verb an employer's name goes with is one you're said to do now: the one after it where the name opens the clause,
    "At Contoso, I lead" and "As lead engineer at Contoso, I run", and otherwise the last one before it."""
    where = _WHERE_I.match(after)
    opens = _OPENS_WITH_IT.search(before)
    then = where or opens and not re.search(r"\bI\b", opens["lead"]) and not _NOT_NOW.search(opens["lead"]) and _THEN_I.match(after)
    if then and (does := _I_DO.match(after, then.end())):
        # What follows that verb isn't between it and the name, so only its own tense counts.
        return _does_now(does, after[does.end():does.end() + 20].split(",")[0].split(";")[0]) if does["short"] or does["verb"] == "am" else _does_now(does, "")
    if opens and re.match(r",?\s+I\b", after):
        return False
    said = next(iter([*_I_DO.finditer(before)][-1:]), None)
    if said is None:
        nobody = _NOW_NOBODY.search(before)
        if nobody is None or re.search(r"\bmy\b", before, re.I):
            return False
        who, what = re.sub(r"^\W*(?:and|but)\b", "", nobody["who"], flags=re.I).strip(" ,;:—–-*•+"), nobody["what"]
        if (who and not _ENDS_IN_A_TITLE.search(who) or _NOT_NOW.search(who) or _of_then(what)
                or any(map(_past, re.findall(r"[\w'’-]+", before[:nobody.start("now")])))):
            return False
        return bool(re.match(r"\w+ing\b", what) and not _NOT_AT_WORK.match(what) and (nobody["now"] or who)
                    or nobody["now"] and (not what.strip() or _ENDS_IN_A_TITLE.search(what)))
    what = before[said.end():]
    if not _AT_THE_NAME.search(what):
        return False
    again = next(iter([*_AND_NOW.finditer(what)][-1:]), None)
    if again and not _past(again["verb"]) and not _NO_JOB.match(again["verb"]) and not _of_then(what[again.end():]):
        return True
    return _does_now(said, what)


@functools.lru_cache(maxsize=16)
def _employer_ends(record: str) -> dict[str, tuple[tuple[int, int], str]]:
    """The last end the record gives each employer, by the employer's name: the year and month, year 9999 where a role has no end, and as
    the record writes it. One with no dates isn't among them."""
    names: dict[str, str] = {}
    ends: dict[str, list[tuple[tuple[int, int], str]]] = {}
    here = ""
    for row in record.splitlines():
        line = row.strip()
        parts = _role_parts(line) if line.startswith(("### ", "#### ")) else []
        if line.startswith("### ") and parts:
            here = _legal_core(parts[0]).casefold()
            names.setdefault(here, parts[0])
        elif line.startswith(("# ", "## ", "### ")):
            here = ""
        for part in parts if here else ():
            if (found := ROLE_RANGE.fullmatch(part)):
                _month, _year, end_month, end_year, ongoing = found.groups()
                until = (9999, 12) if ongoing else (int(end_year), _month_number(end_month, 12))
                ends.setdefault(here, []).append((until, " ".join(filter(None, (end_month, end_year)))))
    return {names[key]: max(found) for key, found in ends.items()}


@functools.lru_cache(maxsize=16)
def _left_employers(record: str, year: int, month: int) -> tuple[tuple[str, re.Pattern[str], str], ...]:
    """Each employer the record has you leaving before this month, as its name, how a line names it and when, as the record
    writes it. One with a role that has no end, or an end still ahead, isn't among them, nor one with no dates."""
    shown = list(dict.fromkeys(parts[0] for row in record.splitlines() if row.strip().startswith("### ") and (parts := _role_parts(row.strip()))))
    return tuple((name, _employer_named(name, shown), when) for name, (until, when) in _employer_ends(record).items() if until < (year, month))


def _last_left(record: str, year: int, month: int) -> str:
    """When the last job on record ended, as the record writes it, or "" where one goes on, or its end is ahead or isn't given."""
    ends = _employer_ends(record)
    until, when = max(ends.values(), default=((9999, 12), ""))
    named = {_legal_core(parts[0]).casefold() for row in record.splitlines() if row.strip().startswith("### ") and (parts := _role_parts(row.strip()))}
    return when if until < (year, month) and named <= {_legal_core(name).casefold() for name in ends} else ""


def _works_there(before: str, after: str, alone: bool) -> bool:
    """Whether the words around an employer's name say you work there now. `alone` is whether the sentence names no other, since
    "at Contoso and Fabrikam since 2012" is a career."""
    if _beside_the_name(before, after):
        return True
    now = _I_NOW.search(before)
    if now and not _NOT_NOW.search(now["what"]) and not (_NOT_AT_WORK if now["am"] else _NOT_WORK).match(now["what"]) and (now["am"] or now["what"]):
        return True
    work = _I_WORK.search(before)
    if work and not _NOT_NOW.search(work["what"]):
        return True
    am = _I_AM.search(before)
    if am and not _NOT_NOW.search(am["what"]) and (re.match(r"employed\b", am["what"]) or _ENDS_IN_A_TITLE.search(am["what"])):
        return True
    then = _THEN_I_NOW.match(after) if _AT_IT.search(before) else None
    if then and not (_NOT_AT_WORK if then["am"] else _NOT_WORK).match(then["what"]):
        return True
    mine = _MINE_NOW.search(before)
    if mine and not _NOT_NOW.search(mine["what"]) or _IS_MINE_NOW.match(after):
        return True
    have = _I_HAVE.search(before)
    if not have or not alone or _NOT_NOW.search(have["what"]) or re.search(r"\b(?:until|left)\b", after):
        return False
    return bool(_SINCE_AFTER.match(after) or _SINCE_OPENS.match(before))


def still_there_warnings(rows: Iterable[str], record: str, label: str, set_aside_text: Callable[[str], str], today: date | None = None) -> list[str]:
    """A warning for each sentence that says you work at an employer the record, the heading source's text, has you leaving: "I lead
    firmware at ...", "Currently Principal Engineer at ...", "My current employer, ...", "I have been ... since". And for one that speaks of
    your current job where the record has every job over."""
    today = today or date.today()
    left = _left_employers(record, today.year, today.month)
    over = _last_left(record, today.year, today.month)
    warnings: list[str] = []
    for row in rows if left else ():
        line = row.strip()
        if line.startswith(("#", "= ", "@ ")):
            continue
        for sentence in _sentences(line):
            said = without_citations(set_aside_text(sentence))
            found = [(name, when, m) for name, pattern, when in left for m in pattern.finditer(said)]
            named = {name for name, _when, _m in found} | set(_others_named(said, record, {name for name, _pattern, _when in left}) if found else ())
            quoted = " ".join(_BULLET.sub("", without_citations(sentence), count=1).split())[:160]
            there = next(((name, when) for name, when, m in found
                          if _works_there(said[max(0, m.start() - 160):m.start()], said[m.end():m.end() + 100], len(named) == 1)), None)
            if there:
                warnings.append(f"{label} says you still work at {there[0]} in {quoted!r}, and your record has you leaving in {there[1]}. "
                                "Put it in the past, or correct your record.")
            elif over and (_MY_POST.search(said) or _works_now(said, record)):
                warnings.append(f"{label} speaks of a job you have now in {quoted!r}, and your record has the last one ending in {over}. "
                                "Put it in the past, or correct your record.")
    return list(dict.fromkeys(warnings))


def _roles_said(record: str) -> list[tuple[str, str, str, str]]:
    """Each role on record: its employer's line, its own, the one of the two that gives its dates, and what was done there. A role with no
    dates of its own has its employer's, as the import writes a job dated beside the employer's name. An employer's line with roles under
    it is no role, and one with none is."""
    def dated(row: str) -> bool:
        return any(map(ROLE_RANGE.fullmatch, _role_parts(row)))

    blocks: list[tuple[str, str, list[str]]] = []
    employer = ""
    for row in map(str.strip, record.splitlines()):
        if row.startswith("### "):
            employer = row
            blocks.append((row, row, []))
        elif row.startswith("#### "):
            if blocks and blocks[-1][1] == blocks[-1][0] == employer and employer:
                blocks.pop()
            blocks.append((employer, row, []))
        elif row.startswith("#"):
            employer = ""
            blocks.append(("", "", []))
        elif blocks:
            blocks[-1][2].append(row)
    return [(over, role, role if dated(role) else over, " ".join(said)) for over, role, said in blocks if role]


@functools.lru_cache(maxsize=16)
def _roles_held(record: str, year: int, month: int) -> tuple[tuple[str, int, int], ...]:
    """Each role with dates on record, as its line, and its first month and the one after its last, counted from year 0."""
    return tuple((role, *months) for _over, role, dated, _said in _roles_said(record) for months in _months_of(dated, year, month))


def _months_of(line: str, year: int, month: int) -> list[tuple[int, int]]:
    """The first month and the one after the last of each range of dates on a role's line."""
    found = []
    for span in filter(None, map(ROLE_RANGE.fullmatch, _role_parts(line))):
        first, start, last, end, ongoing = span.groups()
        to = 12 * year + month if ongoing else 12 * int(end) + _month_number(last, 12)
        found.append((12 * int(start) + _month_number(first, 1) - 1, min(to, 12 * year + month)))
    return found


@functools.lru_cache(maxsize=16)
def _roles_work(record: str, year: int, month: int) -> dict[tuple[str, int, int], tuple[frozenset[str], ...]]:
    """What the record says each role held was: the words of its employer, of its title, and of both with what was done there."""
    found: dict[tuple[str, int, int], tuple[frozenset[str], ...]] = {}
    for over, role, dated, said in _roles_said(record):
        name, title = (next(iter(_role_parts(row)), "") for row in (over, role))
        stems = tuple(_measure_stems(_MEASURE_WORD.findall(text), source=True) for text in (name, title, f"{name} {title} {said}"))
        found.update({(role, *months): stems for months in _months_of(dated, year, month)})
    return found


def _roles_of(about: frozenset[str], roles: tuple[tuple[str, int, int], ...],
              work: dict[tuple[str, int, int], tuple[frozenset[str], ...]]) -> tuple[tuple[str, int, int], ...]:
    """The roles that were what a length of time is said to be of, none where none says so. An employer's own name says what the work was,
    "Quill Dental", so the jobs elsewhere weren't in dental offices. A craft may go unsaid in a job that had it, so there a role under a
    title like those counts too: an embedded engineer's years for firmware."""
    def shared(role: tuple[str, int, int], part: int) -> int:
        said = work.get(role, (frozenset(),) * 3)[part]
        return sum(1 for stem in about if any(_same_noun(stem, other) for other in said))

    named = tuple(role for role in roles if shared(role, 0))
    if named:
        return tuple(role for role in roles if role in named or shared(role, 2) >= max(shared(one, 2) for one in named))
    fit = [role for role in roles if shared(role, 2)]
    titles = frozenset[str]().union(*(work[role][1] for role in fit))
    return tuple(role for role in roles if role in fit or role in work and work[role][1] & titles)


_WITH_WHOM = re.compile(r"\s+(?:at|with|for)\s+(?:the\s+)?(?P<name>[A-Z][^.,;:()]{1,60}?)(?=[.,;:()]|\s+(?:and|as|in|I|where|who)\b|$)")


def _years_of(roles: Iterable[tuple[str, int, int]]) -> float:
    """How many years some roles cover, months two of them share once."""
    months: set[int] = set()
    for _line, start, end in roles:
        months.update(range(start, end))
    return len(months) / 12


# Said of a length of time, what says it's leading people, which only the roles that did are the years of.
_LEADING = re.compile(r"\b(?:manag\w+|led|lead(?:ing|ership)?|supervis\w+|direct(?:ing|ion)|heading)\b(?!\s+(?:edge|time))", re.I)
_NOT_YOURS = re.compile(r"\b(?:you|your|its|it|their|they|he|she|company|industry|team|product|system|business|has|been\s+around)\b[^.;:]*$", re.I)
_ITS_NAME_HAS = re.compile(r",?\s+(?!I\b)[A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*)*\s+(?:has|have|was)\b")  # "For two decades, Contoso has".
# The words of a title that say its holder leads people. The other words in LEAD_HEADS are as often a senior engineer's.
_LEADS_PEOPLE = LEAD_HEADS - {"principal", "architect", "controller"}
_YEARS_SAID = re.compile(r"\b(\d{1,2})\+?\s+years?\b", re.I)


def decade_warnings(rows: Iterable[str], record: str, sources: str, label: str, today: date | None = None) -> list[str]:
    """A warning for each length of time a draft gives you in decades, or in years written as a word, that neither the dates on record make
    true nor a source gives: "two decades" is 20 years, which the numbers check doesn't read (figures.decades). Where the record says which
    roles were of that work, or at that employer, theirs are the years."""
    today = today or date.today()
    warnings: list[str] = []
    for row in rows:
        if row.lstrip().startswith(("#", "= ", "@ ")) or not re.search(r"decade|years", row, re.I):
            continue
        for sentence in _sentences(row):
            for found in figures.decades(sentence):
                mine = re.split(r"\b(?:I|my|me)\b", sentence[max(0, found.start - MEASURE_REACH):found.start])[-1]
                if _NOT_YOURS.search(mine) or _ITS_NAME_HAS.match(sentence, found.start + len(found.said)):
                    continue
                about = _measure_stems(_MEASURE_WORD.findall(found.of)) - {_stem("experience"), "experienc", "career", "background", "industry"}
                roles = _roles_held(record, today.year, today.month)
                end = found.start + len(found.said)
                then = re.match(r",?\s+I(?:['’]ve|\s+have)?\s+(?P<did>\w+)", sentence[end:end + 40])  # "For over a decade I have led teams."
                there = _WITH_WHOM.match(sentence, end)
                if _LEADING.search(found.of or (then["did"] if then else "") or mine):
                    roles = tuple(role for role in roles if _LEADS_PEOPLE & {_title_word(word) for word in re.findall(r"[\w'’-]+", role[0])})
                work = _roles_work(record, today.year, today.month)
                fit = _roles_of(about or (_measure_stems(_MEASURE_WORD.findall(there["name"])) if there else frozenset()), roles, work)
                years = _years_of(fit or roles)
                known = not about or any(_same_noun(stem, other) for stem in about for other in _measure_stems(_MEASURE_WORD.findall(sources), source=True))
                if known and years >= found.least or _length_given(found, about, sources):
                    continue
                quoted = " ".join(_BULLET.sub("", sentence, count=1).split())[:160]
                comes = f" Your record's dates come to {years:.0f}." if known and years >= 1 else ""
                least = " or more" if found.said.lower() == "decades" else ""
                comes = comes if not fit or not comes else f" Your record's dates for that work come to {years:.0f}."
                same = f", or {found.years} years{least}," if "decade" in found.said.lower() else ""
                warnings.append(f"{label} gives {found.said}{same} in {quoted!r}, and no line of your sources gives that."
                                f"{comes} If it's true, add it to your fact bank; if not, change the line.")
    return list(dict.fromkeys(warnings))


def _length_given(found: figures.Decades, about: frozenset[str], sources: str) -> bool:
    """Whether a line of the sources gives as long a time, in years or in decades, for what a draft says it of."""
    for row in sources.splitlines():
        if not re.search(r"decade|years?\b", row, re.I):
            continue
        for said in _sentences(row):
            longest = max([*(int(m[1]) for m in _YEARS_SAID.finditer(said)), *(one.years for one in figures.decades(said))], default=0)
            if longest >= found.least and (not about or _shares(about, ((said, _measure_stems(_MEASURE_WORD.findall(said), source=True)),))):
                return True
    return False


def _others_named(said: str, record: str, left: set[str]) -> list[str]:
    """The employers on record besides those you left that a sentence names."""
    names = list(dict.fromkeys(parts[0] for row in record.splitlines() if row.strip().startswith("### ") and (parts := _role_parts(row.strip()))))
    return [name for name in names if name not in left and _employer_named(name, names).search(said)]


def tool_warnings(body: str, sources: str, posting: str, label: str, flagged: list[str]) -> list[str]:
    """A warning for each tool a draft names that the sources have only under another name the terms check takes for it: "C++" where they
    have C, or "Go" where they have the word "go" (toolnames). `flagged` is the terms already named as not on record."""
    rows: list[tuple[str, bool]] = []
    listing = False
    for row in body.splitlines():
        if row.startswith("## "):
            listing = bool(_SKILLS_HEADING.match(row))
        if row.strip() and not row.lstrip().startswith(("#", "= ", "@ ")):
            rows.append((row, listing or bool(_SKILLS_LABEL.match(row))))
    warnings: list[str] = []
    told = set(flagged)
    for name, line, held in toolnames.marked(rows, sources):
        if name not in told:
            told.add(name)
            has = f"your sources have only {held}" if held else "no line of your sources does"
            warnings.append(f"{label} names {name} in {_sentence_with(name, line)!r}, and {has}. "
                            "If that's true, add it to your fact bank; if not, take it out.")
    beside: dict[str, list[str]] = {}  # Those of one sentence are said together.
    for name, line, _sources_have in toolnames.worded(rows, sources, posting):
        if name not in told:
            told.add(name)
            beside.setdefault(_sentence_with(name, line), []).append(name)
    for line, names in beside.items():
        one = len(names) == 1
        words = [repr(name.lower()) for name in names]
        warnings.append(f"{label} names {_and(names)} in {line!r}, and your sources have {_and(words)} only as "
                        f"{'an ordinary word' if one else 'ordinary words'}. "
                        "If that's true, add it to your fact bank; if not, take it out.")
    return warnings


def _and(said: list[str]) -> str:
    """Things listed as a sentence does: "Go", "Go and React", "Go, React and Swift"."""
    return " and ".join(filter(None, (", ".join(said[:-1]), said[-1])))


def _sentence_with(name: str, line: str) -> str:
    """The sentence of a line that has a name in it, as a finding quotes it."""
    return " ".join(next((said for said in _sentences(line) if name in said), line).split())[:160]


def education_warnings(rows: Iterable[str], record: str, sources: str, label: str, set_aside_text: Callable[[str], str]) -> list[str]:
    """A warning for each line under a resume's Education that no one line of the record gives, whatever part of it differs, and for
    each sentence anywhere that says you have a degree, honors or a clearance that no source names."""
    warnings: list[str] = []
    for line, listed in education.lines_of(rows):
        said = without_citations(line)
        quoted = " ".join(_BULLET.sub("", said, count=1).split())
        nearest = education.unlike(said, record, sources) if listed and label == "Resume" else None
        if nearest is not None:
            warnings.append(f"{label}'s Education has {quoted[:160]!r}, which your master resume doesn't. "
                            + (f"It has {nearest[:160]!r}. " if nearest else "") + "Make it match, or correct the master.")
            continue
        for sentence in _sentences(said):
            plain, quoted = set_aside_text(sentence), " ".join(_BULLET.sub("", sentence, count=1).split())[:160]
            claimed = [what for _at, what in education.claims(plain, sources, label == "Resume")]
            warnings += [f"{label} says you have {what} in {quoted!r}, and no line of your sources "
                         "does. If it's true, add it to your fact bank; if not, take it out." for what in claimed]
            if label == "Answer" and not claimed and (bare := education.answered(plain)) and (nearest := education.unlike(bare, record, sources)) is not None:
                warnings.append(f"{label} gives {quoted!r}, which your master resume doesn't. " + (f"It has {nearest[:160]!r}. " if nearest else "")
                                + "Make it match, or correct the master.")
            legal = [what for what in education.standing(plain, sources) if "a security clearance" not in claimed or not what.endswith("a clearance")]
            if legal:
                warnings.append(f"{label} says {_and(legal)} in {quoted!r}, and no line of your sources does. Only you can say that.")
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


# What a letter's or an answer's sentence says you did: "I" or "we" with a verb in the past, or that verb opening an answer.
_WE_DID = re.compile(rf"\b(?:I|we|We)(?:['’]ve|\s+have)?(?:\s+{_ADVERB})*\s+(?P<verb>[a-z][\w'’-]*)|^\W*(?P<opens>[A-Z][a-z'’-]+)\b")
# Work done for somebody or put before them, by the root of its verb. What you learned, saw, used or were part of says less.
_FOR_OTHERS = frozenset(map(_root, [
    "build", "rebuild", "rebuilt", "design", "redesign", "develop", "create", "write", "rewrite", "rewrote", "launch", "ship", "sell", "founded",
    "co-founded", "open", "sign", "negotiate", "secure", "win", "publish", "author", "co-author", "present", "speak", "give", "lead", "manage", "run",
    "direct", "consult", "advise", "audit", "implement", "migrate", "install", "deliver", "raise", "save", "land", "train", "serve", "invent", "patent",
    "license", "acquire", "produce", "edit", "supply", "represent"]))
# A publication, an award, a product or a business somebody else runs. Each is said the same in any trade, and a record that has one names it.
# "The new software" and "our clinic" are where you worked, so neither counts, and a business only as one of others: "a bank", "restaurants".
_PUBLIC = (r"(?:papers?|articles?|textbooks?|books?(?=\s+(?:on|about|called|titled)\b|\W*$)|stud(?:y|ies)|journals?|patents?|keynotes?|conferences?|"
           r"documentar(?:y|ies)|awards?|prizes?|medals?|grants?|"
           r"software|platforms?|apps?|curricul(?:um|a)|campaigns?|start-?ups?|mergers?)")
_BUSINESS = (r"(?:compan(?:y|ies)|corporations?|banks?|airlines?|hospitals?|clinics?|agenc(?:y|ies)|firms?|chains?|universit(?:y|ies)|governments?|nonprofits?|"
             r"manufacturers?|retailers?|restaurants?|hotels?|factor(?:y|ies)|plant|(?<=\w\s)(?<!ing\s)plants|distributors?|clients?|insurers?|pharmac(?:y|ies)|brands?|districts?|studios?)")
_CLAIMED_THING = re.compile(rf"(?<![\w'’-])(?:(?P<thing>{_PUBLIC})(?!\s+(?:clubs?|fairs?|drives?|reports?|shel(?:f|ves)|lists?|guides?|halls?|groups?|"
                            rf"orders?|charts?)\b)|"
                            rf"(?P<business>{_BUSINESS}))(?![\w'’-])", re.I)
_WON = re.compile(r"(?:award|prize|medal)s?", re.I)
_ONE_OF_THEM = re.compile(r"\b(?:an?|other|several|many|some|few|dozens\s+of|hundreds\s+of|\d+|two|three|four|five|six|seven|eight|nine|"
                          r"ten)\s+(?:[\w'’-]+\s+){0,3}$", re.I)
_THEIR_OWN = re.compile(r"(?:\b(?:the|our|my|its|his|her|their|this|that|each|every|whole|same)|\w['’]s?)\s+(?:[\w'’-]+\s+){0,2}$", re.I)
_CLAIM_ENDS = re.compile(r"[;:—]|\b(?:when|because|after|before|while|until|since|so|if|but|though|although|where|than|like|instead)\b", re.I)
# Where it was, not what it was: "I trained at a hospital", "I wrote to three companies".
_ONLY_WHERE = re.compile(r"\s+(?:at|in|from|with|to|near|through)\b", re.I)
_OF_THE_READER = re.compile(r"\b(?:you|yours?|this\s+(?:letter|note|form|application|answer))\b", re.I)


def _not_on_record(claim: str, held: frozenset[str]) -> list[str]:
    """The publications, awards, products and businesses that a claim of work names and the record doesn't, each as the claim has it."""
    found: list[str] = []
    for m in _CLAIMED_THING.finditer(claim):
        name, before = m[0], claim[max(0, m.start() - 60):m.start()]
        if not _WON.fullmatch(name) and not _ONE_OF_THEM.search(before) and (_THEIR_OWN.search(before) or m["business"] and not name.endswith("s")):
            continue
        root = _root(_stem(name))
        if root not in held and not any(len(root) >= 5 and other.startswith(root) or len(other) >= 5 and root.startswith(other) for other in held):
            found.append(f'"{name.lower()}"')
    return list(dict.fromkeys(found))


def unfound_warnings(rows: Iterable[str], sources: str, label: str, patterns: list[str], set_aside_text: Callable[[str], str],
                     given: Iterable[str] = ()) -> list[str]:
    """A warning for each sentence of a letter or an answer that says you did work with something out in the world that the record never
    names: a paper, an award, an app, a client. A letter tells much that no record has, such as what you noticed or how you came to the work,
    so nothing else in one is asked about. A sentence a warning of `given` quotes already is said once."""
    known = _fact_rows(sources)
    if len(known) < FEW_FACTS:
        return []
    held = _roots_on_record(known)
    warnings: list[str] = []
    for row in rows:
        if row.lstrip().startswith(("#", "= ", "@ ")) or DATE_LINE.fullmatch(row.strip()):
            continue
        for sentence in _sentences(_BULLET.sub("", row, count=1)):
            if (not _CLAIMED_THING.search(sentence) or _OF_THE_READER.search(sentence) or _AT_HOME.search(sentence) or _DENIES.search(sentence)
                    or any(mentions(pattern, sentence) for pattern in patterns)):
                continue
            said = set_aside_text(sentence)
            missing: list[str] = []
            for m in _WE_DID.finditer(said):
                verb = (m["verb"] or m["opens"]).lower()
                holds = verb == "hold" and re.match(r"[^.,;]{0,30}\bpatents?\b", said[m.end():])
                if not m["verb"] and label != "Answer" or not holds and (not _past(verb) or _root(verb) not in _FOR_OTHERS):
                    continue
                if verb not in ("spoke", "presented", "consulted") and _ONLY_WHERE.match(said, m.end()):
                    continue
                missing += _not_on_record(_CLAIM_ENDS.split(said[m.end():m.end() + MEASURE_REACH], maxsplit=1)[0], held)
            if missing and not any(" ".join(sentence.split())[:60] in one for one in given):
                warnings.append(f"{label} says {' '.join(sentence.split())[:160]!r}, and Pyrite can't find {_or(list(dict.fromkeys(missing))[:4])} on your "
                                "record. If the line is true, add it to your fact bank; if not, take it out.")
    return list(dict.fromkeys(warnings))


def _or(said: list[str]) -> str:
    return " or ".join(filter(None, (", ".join(said[:-1]), said[-1])))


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


def _whole_title_end(text: str, target: str, start: int, end: int) -> int | None:
    """Where the job's own title in parts ends, when text[start:end], a title in a line read by _title_line, is part of
    it written whole; None otherwise, and always for a title in one piece (#530)."""
    pattern = _in_parts(target) if target.strip() else None
    if pattern is None:
        return None
    return next((whole.end() for whole in pattern.finditer(text) if whole.start() <= start and end <= whole.end()), None)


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
    prints[CHECKER_KEY], prints[MONTH_KEY] = CHECKER_VERSION, this_month()
    return prints


def this_month() -> str:
    return date.today().strftime("%Y-%m")


def sources_changed(cfg: dict[str, Any], recorded: dict[str, Any] | None) -> list[str]:
    """Which sources or rules changed after a pass, with CHECKER_KEY when an older checker gave it, or one from before
    the checker was recorded, and MONTH_KEY when it was given in another month. A pass from before any of these were
    recorded has nothing to compare. The demo's are left as they are, since nothing checks them again."""
    if not recorded:
        return []
    now: dict[str, Any] = source_fingerprints(cfg)
    if IS_EXAMPLE:
        now[MONTH_KEY] = recorded.get(MONTH_KEY)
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
    if MONTH_KEY in sources:
        sources.remove(MONTH_KEY)
        reasons.append("The assay passed the draft in an earlier month, and what it says of now may be out of date.")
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
