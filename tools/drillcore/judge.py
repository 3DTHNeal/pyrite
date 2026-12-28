"""The assay as the judge of a draft. The notes are the draft's fact bank: a draft may state only what they support.

Each draft in the workspace's drafts folder (or each draft named) is held to the assay's checks. A draft is a Markdown
file, or a Word document or PDF that `drafts.read_draft` reads as text:

- `numbers`: every number, percentage, multiple and spelled-out number in the draft must be in the notes, with the
  same value and scale (the assay's `EXACT` policy). The notes are read without their Sources and Gaps and cautions
  sections, their web addresses and their source keys. A figure the notes don't hold, but the text of a source they
  cite does (the assay's `MEASURED` policy, which allows another scale or more decimal places), is a warning: it's
  supported by a source, not by the notes. Dates, years and identifiers are set aside first, as `check` sets them aside.
  A bare figure is read in the unit a line's label or its table states ("COMPUTED, US$ millions: 418.6", a table under
  "US$ millions" or a column headed "Cost ($M)"), in the notes and in the draft, and passes as written or in that unit.
  In a table that names its currency ("Line (EUR)"), a figure written with a lowercase m, 46.3m, is in millions.
  Thousands grouped by spaces, as a note quoting a source writes "58 000", are one number, and a figure in cents is
  the same amount in whole units: 62 cents is $0.62.
  A figure that rounds one the notes give more exactly, at the same scale and to the precision it's written to (7.4%
  for 7.36%), passes, and says so, naming the line: it's listed with `--all` and in data/assay.csv as a pass with its
  reason. So does a bare figure that rounds one in the unit its own table states: (8.4) under "US$ millions" for the
  notes' (8,437) thousand. A percentage to one digit, "up 7%" for 6.8%, rounds only on a line sharing a describing word
  with its sentence, where the clause giving the figure names nothing else, and a whole number's trailing zeros are
  rounding only after a word of approximation, "some 4,200" for 4,215 (`approximate`). A whole percent rounds a rate
  of 1% or more as any figure rounds; any other figure given to one significant figure stands no more than a tenth from
  the notes' figure, and a count or amount never rounds one halfway between two, so "about 4,000" is 4,215 but "around
  500" isn't 550 (`too_far`). A figure in cents rounds in whole units, either way: "62 cents" rounds "62.4 cents".
  The notes' line must share a describing word of its own with the draft's sentence, give the figure for the
  sentence's period, where both say one (`unbinding`), and give it moving the way the sentence does, where both say
  ("rose 7%" isn't a fall of 6.8%, though "improved by 7%" may be); a figure inside a quotation is never a rounding,
  and a worked-out line's input isn't a figure it gives (`working_input`). A rounding refused for any of these reasons
  says why, and one refused for its period, its direction or its distance, by the line sharing most words with the
  sentence, or one that doesn't round the figure a line about what the sentence names gives, fails even where a source
  gives the notes' figure more exactly: that's the same figure. A figure the notes hold as
  written, for a year other than the one the sentence gives it, is a warning (`another_year`).
  A figure the notes hold is held to what they hold it for, too: when every line of the notes that states it shares no
  word with the draft's sentence (its heading and its table's header count as the line's), it's a warning, since the
  figure may be one the notes give for something else, and it names the notes' lines most like the sentence. This is
  `check`'s test of a row against its source, here of a draft against its notes.
  When the notes give a figure the draft states only in another form, bare in a table that states no unit, or written
  another way, on a line that shares two words with the draft's sentence, the finding names that line and says to
  state the unit there, rather than naming a source that happens to hold the figure. Its verdict is what it was.
  A figure the notes hold is held to what they say it is, too, on the lines that give it for what the draft's sentence
  names (one describing word in common, or two for a figure as short as $3.8M or tenfold). Each of these is a warning:
  - when one of those lines works it out from figures `claims` matched to the SEC's facts, and the facts as filed
    don't give it to the place written (`filed`), and none of those lines states it from a source it cites: the draft
    copies a rounding of rounded figures, and the finding says what the facts as filed give;
  - when every one of those lines gives an amount as a change, near the figure ("$3.8M of incremental duty cost",
    "$2.1 million higher costs"), and the draft's sentence has no word of change: it states a change as a level;
  - when every one of those lines gives the figure as someone's estimate or claim ("a 10x estimated cost saving", "a
    vendor's claim"), and the draft's sentence neither says whose ("estimates", "says", "expects") nor names a source
    in brackets: it states an estimate as a fact.
- `quotations`: each quotation in the draft, read as `check` reads one in a note, must be one the notes quote word for
  word. One the notes give only as their own words, or only a cited source's text holds, is a warning, and so is a
  term of a word or two in quotation marks they don't give; any other fails.
- `titles`: a title or credential in the draft must be one the notes give, read whole. A title made of the notes' words
  but given by none of them, such as "Senior Vice President" from a senior engineer and a vice president, is a warning.
- `links`: every web address, domain or email in the draft must be one the notes write, Sources lists included, or the
  SEC's structured data for a company `[[sec.company]]` lists, which `claims` holds the notes to. An address the author
  knows the notes won't write, such as an article's DOI cited for a framework, passes when `[assay.accept_addresses]`
  names it whole and says why: a pass with that reason, and part of the seal.
- `names`: no confidential name listed in the settings may appear, however it's split, joined or pluralized, except
  where `[assay.allowed]` lets it stand: in a caption, a source line, a reference list or an in-text citation.
- `claims`: a sentence matching a pattern listed as unsupported fails, unless it names the claim only to deny it.
- `judgments`: a sentence matching a pattern listed as a judgment fails unless it says whose judgment it is ("in the
  author's view") or cites a source.
- `plans`: with `[assay] cutoff` set, a sentence about a plan or an expectation ("is planned to open", "expects")
  that dates it, after that word, to a period already begun by the data cut-off ("the second half of 2026", with a
  cut-off of 2026-10-31) is a warning: by then the plan had partly happened or slipped (`plans`).

A draft's reference list, under a heading such as "References", isn't judged for numbers, titles, claims or judgments:
its years, page ranges and filing numbers are no claims of the draft's, and `proof` reads its entries. Its addresses are
judged, and it's read for confidential names. Nor is a section that `[drafts] records` names, such as a log of prompts
quoted word for word, judged for anything but confidential names.

Every verdict is sealed: a hash of the draft's exact text, of the notes, of the fetched sources' text and of the rules
(the settings and the code that judged), so a recorded pass no longer vouches for a draft once any of them changes.
Each draft's verdict and seal go in the `assay_verdicts` table, and every result in data/assay.csv.

The settings, in the workspace's settings file:

    [assay]
    forbidden = ["Kestrel", "Project Osprey"]   # confidential names
    unsupported = ["record (?:year|quarter)"]   # claims the notes don't support, as regular expressions
    disclaimers = ["\\\\bnot\\\\b", "\\\\bnever\\\\b"]  # what opens a denial; a short list of negatives if left out
    judgments = ["\\\\bshould\\\\b"]               # opinions that must be attributed or cited, as regular expressions
    attributions = ["in the author's view"]     # what attributes one; `ATTRIBUTIONS` if left out
    cutoff = 2026-10-31                          # the day the data were closed: plans dated before it are warned of

    [assay.allowed]                             # where a confidential name may stand, any of: "captions",
    "Kestrel" = ["captions", "sources"]         # "sources", "references" and "citations"

    [assay.accept_addresses]                    # addresses the notes don't write, each with why it's accepted
    "https://doi.org/10.0000/frames.2019" = "a framework article; the notes hold none of its figures"

This reads the drafts and judges them. It never changes or writes one: the tool checks what a person wrote.
"""
import argparse
import csv
import dataclasses
import fnmatch
import json
import re
import sqlite3
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import assay
from assay import claims as assay_claims
from assay import links as assay_links
from assay import names as assay_names
from assay import numbers as assay_numbers
from assay import seal as assay_seal
from assay import text as assay_text
from assay import titles as assay_titles
from assay.findings import Finding

from . import consistency, drafts, filed, history, plans, quotes, research, statements
from .overlap import draft_files, drafts_folder, records
from .sourcedb import WORKED_OUT, cells, keys_by_note, note_files, note_lines, notes_folder, now, table_headers
from .workspace import Workspace, WorkspaceError

# The notes are the draft's fact bank, written for this purpose, so a figure must be there at the same value and scale,
# as under the assay's exact policy. What measures nothing (a date, a year, a period label, an identifier, a unit label)
# is set aside on both sides, as the measured policy does, and an accounting negative is read as its number. Thousands
# grouped by spaces, as a note quoting a source may write them ("58 000 or fewer"), are one number, as 58,000 is. A
# figure in cents is the same amount in whole units: a draft's 62 cents is the notes' $0.62.
NOTES_POLICY = dataclasses.replace(assay_numbers.EXACT, set_aside=assay_numbers.MEASURED.set_aside, negatives=True,
                                   spaced_thousands=True, cents=True)

CHECKS = ("numbers", "quotations", "titles", "links", "names", "claims", "judgments", "plans")
PASS, WARN, FAIL = "pass", "warn", "fail"
# The row that gives a draft's verdict, with its seal as the item.
VERDICT = "verdict"
REPORT = "assay.csv"
# The parts of a note that are evidence. A Sources list gives addresses and a Gaps and cautions section says what the
# notes couldn't establish, so neither approves a figure.
EVIDENCE_SECTIONS = ("notes",)
# What opens a denial when the settings name nothing else: "has not set a record", "no record year", "never a record".
DISCLAIMERS = (r"\bnot\b", r"\bno\b", r"\bnever\b", r"n['’]t\b", r"\bwithout\b", r"\bneither\b", r"\bnor\b")
# What says whose a judgment is, when the settings name nothing else: "in the author's view", "the author's judgment",
# "in my view", "we estimate".
ATTRIBUTIONS = (r"\b(?:in|by) (?:the author['’]s|my|our) (?:view|judg(?:e)?ment|opinion|reading|estimate)",
                r"\bthe author['’]s (?:view|judg(?:e)?ment|opinion|reading|estimate|choice)",
                r"\b(?:chosen|judged|estimated|rated|read) by the author\b", r"\bthe author (?:judges|thinks|estimates|reads|chose)\b",
                r"\b(?:I|we) (?:judge|think|believe|estimate|consider|read|recommend)\b")
# Where a confidential name may be allowed to stand: in a caption (a line that opens "Exhibit E1." or "Figure 2:", or an
# image's description), after "Source:" on a line, under a References heading, or inside an in-text citation.
PLACES = ("captions", "sources", "references", "citations")
CAPTION = re.compile(r"^[\s*_>]*(?:(?:&#91;|\[)?\s*image:|(?:Exhibit|Figure|Fig\.|Table|Chart|Graph|Map)\s+[A-Z]?\d+[A-Za-z]?\s*[.:])", re.I)
SOURCE_LINE = re.compile(r"\bSources?\s*:", re.I)
REFERENCE_HEADING = re.compile(r"^#+\s*(?:\d+[.)]?\s*)?(?:References|Bibliography|Works cited|Reference list|Sources)\b", re.I)
CITATION = drafts.CITATION
# A year with a work's letter, as an author-date citation labels an author's second or eleventh work of a year: 2024b,
# 2024k. Inside a citation it measures nothing, though "2024k" elsewhere reads as 2,024 thousand.
CITED_YEAR = re.compile(r"\b(?:1[5-9]|20)\d{2}[a-z]\b")
# A conditional: "doubling its weight would put C ahead" is the draft's own what-if, so its multiple claims nothing.
HYPOTHETICAL = re.compile(r"\b(?:would|if)\b", re.I)
# A web address as a draft or a note writes one, with or without its scheme.
ADDRESS = re.compile(r"(?:https?://|www\.)[^\s)>\"'`\]]+", re.I)
# The SEC's structured data for one company, as `address` writes its address. `claims` holds the notes to it as facts
# rather than text, so for a company `[[sec.company]]` lists it's a source the workspace holds.
SEC_DATA = re.compile(r"^data\.sec\.gov/.*?CIK0*(?P<cik>\d+)", re.I)
# A run of characters around something `assay.links` found, which is the address a reader sees.
TOKEN = re.compile(r"[^\s()<>\[\]\"'`]+")
# The code that judges, beside the settings: a change to it means an old seal no longer vouches for a draft.
CODE = (Path(__file__), Path(research.__file__), Path(drafts.__file__), Path(plans.__file__), Path(filed.__file__),
        Path(quotes.__file__),
        *sorted(Path(assay.__file__).parent.glob("*.py")))
# What makes a figure a change, on a line of the notes, near the figure: "$3.8M of incremental duty cost", "$4.4 million
# higher costs", "an increase of 12%". And what says so in a draft's sentence, anywhere in it.
AS_CHANGE = re.compile(r"\b(?:incremental|increase[sd]?\s+(?:of|in|by)|higher|lower|additional|added|extra|rise\s+(?:of|in)|"
                       r"rose\s+by|fell\s+by|decrease[sd]?\s+(?:of|in|by)|up\s+by|down\s+by)\b", re.I)
SAYS_CHANGE = re.compile(r"\b(?:incremental|increase[sd]?|increasing|higher|lower|additional|added|adds?|extra|rises?|rose|"
                         r"grew|grow|growth|fell|falls?|drop(?:ped)?|decline[sd]?|up|down|more|less|change[sd]?|gain|cut|"
                         r"savings?|over|against)\b", re.I)
# What makes a figure someone's estimate or claim, on a line of the notes near it: "a 10x estimated cost saving", "a
# vendor's claim", "according to". And what says whose it is, in a draft's sentence: a word of saying or estimating, or a
# source named in brackets, "(CIC, in the prospectus)" or "(Roe 2024)".
AS_ESTIMATE = re.compile(r"\b(?:estimated?|estimates|claims?|according to|marketing|vendor['’]s|projected|targets?)\b", re.I)
SAYS_WHOSE = re.compile(r"\b(?:estimat\w*|claim\w*|accord\w*|says?|said|states?|project\w*|forecast\w*|expects?|expected|"
                        r"targets?|guidance|outlook|assum\w*)\b|\(\s*[A-Z][^()]*?(?:\b\d{4}[a-z]?\b|n\.d\.|,)[^()]*\)")
# How far either side of a figure, on a line of the notes, a word that qualifies it may stand.
QUALIFIER_REACH = 60
# The words that mark a line's figures as worked out ("COMPUTED"): in a heading they say how, not what it's about.
MARKER_WORDS = frozenset(research.describing_words(" ".join(WORKED_OUT)))
# A money amount: a currency or a scale on the figure, so "$3.8M" is judged though it has two figures.
MONEY = re.compile(r"[$€£¥]|\b(?:US\$|USD|EUR|GBP|RMB|CNY)\b|\d\s?(?:[MBK]|bn|million|billion)\b")

SCHEMA = """
CREATE TABLE IF NOT EXISTS assay_verdicts (
    draft TEXT NOT NULL,
    seal TEXT NOT NULL,            -- a hash of the parts below
    verdict TEXT NOT NULL,         -- pass | warn | fail
    failures INTEGER NOT NULL,
    warnings INTEGER NOT NULL,
    parts TEXT NOT NULL,           -- JSON: the hash of the draft, the notes, the sources and the rules
    judged_at TEXT NOT NULL,
    PRIMARY KEY (draft, seal)
);
"""


@dataclass(frozen=True)
class Result:
    """One thing the judge found in a draft, or that a check found nothing."""
    draft: str      # the draft's file name
    line: int       # where it is in the draft; 0 for a check's pass or the draft's verdict
    check: str      # one of CHECKS, or VERDICT
    verdict: str    # PASS, WARN or FAIL
    item: str       # what was judged, as the draft writes it; for a verdict, the seal
    detail: str


@dataclass(frozen=True)
class Rules:
    """The `[assay]` settings, read and checked."""
    forbidden: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = ()
    disclaimers: tuple[str, ...] = DISCLAIMERS
    # Where each confidential name may stand, by name: some of `PLACES`.
    allowed: tuple[tuple[str, tuple[str, ...]], ...] = ()
    judgments: tuple[str, ...] = ()
    attributions: tuple[str, ...] = ATTRIBUTIONS
    # The headings of a draft's sections that are records, not analysis (`[drafts] records`).
    records: tuple[str, ...] = ()
    # Web addresses the author accepts though the notes don't write them, each as `address` compares it, with why
    # (`[assay.accept_addresses]`).
    accepted: tuple[tuple[str, str], ...] = ()
    # The day the workspace's data were closed, as YYYY-MM-DD; "" when it isn't set (`[assay] cutoff`).
    cutoff: str = ""
    # Sets of drafts each held to its own notes, as (the drafts' patterns, the notes' patterns) (`[[assay.scope]]`).
    scopes: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    # The notes a later note supersedes, each with that note (`[notes.superseded]`).
    superseded: tuple[tuple[str, str], ...] = ()
    # The words for documents quoted that aren't sources, such as a brief (`[check.quotations] not_sources`).
    not_sources: tuple[str, ...] = ()

    def places_for(self, name: str) -> tuple[str, ...]:
        return dict(self.allowed).get(name, ())

    def accepts(self, url: str) -> str | None:
        """Why the settings accept a web address the notes don't write, or None when they don't."""
        return dict(self.accepted).get(address(url))

    def name_patterns(self) -> list[tuple[str, str]]:
        """Each confidential name, with the pattern that blocks it however it's split, joined or pluralized. Every entry
        is a name, never a regular expression: one with other characters in it is matched as written."""
        patterns = []
        for name in self.forbidden:
            plain = assay_names.PLAIN_NAME.fullmatch(name) or assay_names.PLAIN_WORDS.fullmatch(name)
            patterns.append((name, assay_names.flexible(name) if plain else assay_names.widen(assay_names.term_pattern(name))))
        return patterns

    def digestible(self) -> dict[str, list[str]]:
        return {"forbidden": list(self.forbidden), "unsupported": list(self.unsupported), "disclaimers": list(self.disclaimers),
                "allowed": [f"{name}: {', '.join(places)}" for name, places in self.allowed],
                "judgments": list(self.judgments), "attributions": list(self.attributions), "records": list(self.records),
                "accepted addresses": [f"{url}: {why}" for url, why in self.accepted],
                **({"cutoff": [self.cutoff]} if self.cutoff else {}),
                **({"scopes": [f"{' '.join(drafts)} <- {' '.join(notes)}" for drafts, notes in self.scopes]} if self.scopes else {}),
                **({"superseded": [f"{old} <- {new}" for old, new in self.superseded]} if self.superseded else {}),
                **({"not sources": list(self.not_sources)} if self.not_sources else {})}

    def elsewhere(self) -> re.Pattern[str] | None:
        """What names a document quoted that isn't a source, as `quotes.not_sources` reads the setting."""
        words = [re.escape(word) for word in self.not_sources]
        return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I) if words else None

    def notes_for(self, ws: Workspace, path: Path) -> list[Path] | None:
        """The notes a draft is held to: those of the one scope whose drafts it's among, or None for every note when
        it's in none. Raises ValueError for a draft two scopes claim, or a scope's pattern that names no note."""
        claimed = [notes for drafts_, notes in self.scopes if any(_matches(path.name, given) for given in drafts_)]
        if not claimed:
            return None
        if len(claimed) > 1:
            raise ValueError(f"{path.name} is among the drafts of {len(claimed)} [[assay.scope]] entries in "
                             f"{ws.config_path}; a draft is held to one scope's notes, so name it in one.")
        every = note_files(ws)
        for given in claimed[0]:
            if not any(_matches(note.name, given) for note in every):
                raise ValueError(f"[[assay.scope]] notes {given!r} in {ws.config_path} matches no note in {notes_folder(ws)}.")
        return [note for note in every if any(_matches(note.name, given) for given in claimed[0])]

    def check_scopes(self, ws: Workspace, drafts_: list[Path]) -> None:
        """Raises ValueError for a scope whose patterns match no draft or no note: misspelled, it would leave the drafts
        it meant held to every note, the very thing a scope is for, without a word."""
        names = [path.name for path in drafts_]
        notes = [note.name for note in note_files(ws)]
        for patterns, notes_ in self.scopes:
            for given in patterns:
                if not any(_matches(name, given) for name in names):
                    raise ValueError(f"[[assay.scope]] drafts {given!r} in {ws.config_path} matches no draft in "
                                     f"{drafts_folder(ws)}.")
            for given in notes_:
                if not any(_matches(name, given) for name in notes):
                    raise ValueError(f"[[assay.scope]] notes {given!r} in {ws.config_path} matches no note in {notes_folder(ws)}.")


def _matches(name: str, pattern: str) -> bool:
    """Whether a file name matches a scope's pattern, in any case: Windows names files without regard to it."""
    return fnmatch.fnmatchcase(name.lower(), pattern.lower())



def rules(ws: Workspace) -> Rules:
    """The workspace's `[assay]` settings. Raises ValueError, saying what to fix, for one that can't be used."""
    found = ws.config().get("assay", {})
    if not isinstance(found, dict):
        raise ValueError(f"[assay] in {ws.config_path} must be a table of settings.")

    def strings(key: str, default: tuple[str, ...], regex: bool) -> tuple[str, ...]:
        given = found.get(key, list(default))
        if not isinstance(given, list) or not all(isinstance(entry, str) and entry.strip() for entry in given):
            raise ValueError(f"[assay] {key} in {ws.config_path} must be a list of words or patterns, none of them blank.")
        if regex:
            for entry in given:
                try:
                    re.compile(entry)
                except re.error as problem:
                    raise ValueError(f"[assay] {key} in {ws.config_path}: {entry!r} isn't a regular expression ({problem}).") from None
        return tuple(given)

    forbidden = strings("forbidden", (), False)
    allowed = found.get("allowed", {})
    if not isinstance(allowed, dict):
        raise ValueError(f"[assay.allowed] in {ws.config_path} must be a table: each confidential name, with a list of where it may stand.")
    places: list[tuple[str, tuple[str, ...]]] = []
    for name, given in allowed.items():
        if name not in forbidden:
            raise ValueError(f"[assay.allowed] in {ws.config_path} names {name!r}, which [assay] forbidden doesn't list.")
        if not isinstance(given, list) or not given or not all(place in PLACES for place in given):
            raise ValueError(f"[assay.allowed] {name!r} in {ws.config_path} must be a list of some of: {', '.join(PLACES)}.")
        places.append((name, tuple(given)))
    return Rules(forbidden, strings("unsupported", (), True), strings("disclaimers", DISCLAIMERS, True), tuple(places),
                 strings("judgments", (), True), strings("attributions", ATTRIBUTIONS, True), records(ws), accepted_addresses(ws, found),
                 cutoff(ws, found), scopes(ws, found), tuple(sorted(superseded(ws).items())), quoted_elsewhere(ws))


def quoted_elsewhere(ws: Workspace) -> tuple[str, ...]:
    """The words `[check.quotations] not_sources` gives for documents quoted that aren't sources, as `check` reads them."""
    given = ws.config().get("check", {}).get("quotations", {}).get("not_sources", [])
    return tuple(str(word).strip() for word in given if str(word).strip()) if isinstance(given, list) else ()


def scopes(ws: Workspace, found: dict[str, Any]) -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
    """Each `[[assay.scope]]`: the file names of the drafts it holds, as patterns, and of the notes it holds them to."""
    given = found.get("scope", [])
    if not isinstance(given, list):
        raise ValueError(f"[[assay.scope]] in {ws.config_path} must be a list of tables, each with drafts and notes.")
    read = []
    for entry in given:
        parts = []
        for key in ("drafts", "notes"):
            if isinstance(entry, dict) and key not in entry:
                raise ValueError(f"An [[assay.scope]] in {ws.config_path} has no {key}: name its {key} as a file name or "
                                 "pattern, or a list of them.")
            value = entry.get(key) if isinstance(entry, dict) else None
            listed = [value] if isinstance(value, str) else value
            if not isinstance(listed, list) or not listed or not all(isinstance(one, str) and one.strip() for one in listed):
                raise ValueError(f"[[assay.scope]] {key} in {ws.config_path} must be a file name or pattern, or a list of them.")
            parts.append(tuple(listed))
        read.append((parts[0], parts[1]))
    return tuple(read)


def cutoff(ws: Workspace, found: dict[str, Any]) -> str:
    """The day `[assay] cutoff` says the data were closed, as YYYY-MM-DD, or "" when it isn't set. A TOML date or a
    string in that form will do."""
    given = found.get("cutoff")
    if given is None:
        return ""
    try:
        return (given if isinstance(given, date) else date.fromisoformat(str(given).strip())).isoformat()
    except ValueError:
        raise ValueError(f"[assay] cutoff in {ws.config_path} must be a date, as cutoff = 2026-10-31.") from None


def accepted_addresses(ws: Workspace, found: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """The web addresses `[assay.accept_addresses]` accepts, each as `address` compares it, with why. Each is one
    address, matched whole: a domain accepts that domain written alone, never every page under it."""
    given = found.get("accept_addresses", {})
    where = f"[assay.accept_addresses] in {ws.config_path}"
    if not isinstance(given, dict):
        raise ValueError(f"{where} must be a table: each web address, with why it's accepted though the notes don't write it.")
    accepted = []
    for url, why in given.items():
        if not ADDRESS.fullmatch(url) and not assay_links.DOMAIN.fullmatch(url.split("/")[0]):
            raise ValueError(f"{where}: {url!r} isn't a web address.")
        if not isinstance(why, str) or not why.strip():
            raise ValueError(f"{where}: {url!r} must say why it's accepted, as a line of text.")
        accepted.append((address(url), why.strip()))
    return tuple(accepted)


def address(url: str) -> str:
    """A web address as it's compared: no scheme or www., the host in lowercase, no trailing punctuation or slash."""
    url = re.sub(r"^(?:https?://)?(?:www\.)?", "", url.rstrip(".,;:*!?"), flags=re.I).split("#")[0].rstrip("/")
    host, _, path = url.partition("/")
    return host.lower() + ("/" + path if path else "")


def sec_companies(ws: Workspace) -> frozenset[int]:
    """The SEC identifiers of the companies `[[sec.company]]` lists, whose structured data `claims` holds the notes to."""
    return frozenset(int(company["cik"]) for company in ws.config().get("sec", {}).get("company", [])
                     if isinstance(company, dict) and str(company.get("cik", "")).isdigit())


def sec_data(found: str, companies: frozenset[int]) -> bool:
    """Whether an address, as `address` writes it, is the SEC's structured data for one of the companies given."""
    sec = SEC_DATA.match(found)
    return sec is not None and int(sec.group("cik")) in companies


@dataclass(frozen=True)
class Row:
    """One line of the notes that states figures, as a draft's figure is bound to it."""
    figures: assay_numbers.Evidence
    # The words it describes its figures by, with its heading's and its table header's, as `research.describing_words` gives.
    labels: dict[str, str]
    # Where it is, as note:line, and its text, for a finding that points a reader at it.
    where: str = ""
    text: str = ""
    # Whether the line, its heading or the prose leading into it says its figures were worked out ("COMPUTED"), so
    # `check` recomputes it and traces its inputs to their sources.
    worked_out: bool = False
    # Whether it states its figures from a source it cites itself, rather than working them out.
    sourced: bool = False
    # The words of what the line is about rather than what it measures: its heading's, and a table row's first cell, where
    # notes name the company or the item ("Larkspur Printing: ratios", "| Ostrava Labs |"), not the column's measure.
    subject: frozenset[str] = frozenset()
    # The one entity the line gives its figures for, as its own text or else its headings name it (`statements.entity_of`),
    # or "" when none of `[consistency] entities` is named, or more than one could be.
    entity: str = ""
    # The cells of its table's header, for a table row: where a column says the year its figures are for.
    header: tuple[str, ...] = ()
    # The heading it stands under.
    heading: str = ""
    # The words of the line itself and its table's header, without its heading's: what a rounding is bound by.
    measures: frozenset[str] = frozenset()


def scaled(read: str, stated: research.Stated | None) -> str:
    """The bare figures of a line of the notes that a unit stated elsewhere applies to, each written out in that unit,
    as "418.6 million" for the 418.6 of "COMPUTED, US$ millions: ... 418.6", or "" for none. Read beside the line, they
    let a draft's $418.6M be the figure the notes give, as `check` reads a table's unit against a source. A figure
    written with a lowercase m in a table that names its currency, 46.3m under "Line (EUR)", is in millions too
    (`research.scale_at`)."""
    if not research.unit_spans(read, stated) and not research.money_spans(read, stated):
        return ""
    return " ".join(f"{format(q.amount, 'f')} {unit}" for q in assay_numbers.quantities(read, NOTES_POLICY)
                    if q.kind == "number" and q.amount is not None and research.BARE.fullmatch(q.text)
                    and (unit := research.scale_at(read, stated, q.start, q.end)))


def note_rows(ws: Workspace, con: sqlite3.Connection, paths: list[Path] | None = None,
              entities: tuple[str, ...] = ()) -> tuple[list[str], list[Row]]:
    """The notes as a draft's evidence: each line outside their Sources and Gaps and cautions sections as the checks
    read it, its bare figures again in the unit its label or table states, and each line of those that states a figure,
    with the words that describe it and the entity it gives them for. Only the notes given, or every note."""
    paths = note_files(ws) if paths is None else paths
    names = [path.name for path in paths]
    known = keys_by_note(con, names, ws.config().get("notes", {}).get("borrows", {}))
    texts = {path.name: path.read_text(encoding="utf-8-sig") for path in paths}
    headers = {name: table_headers(text) for name, text in texts.items()}
    units = {name: research.stated_units(text) for name, text in texts.items()}
    chains = {name: statements.heading_chain(text) for name, text in texts.items()} if entities else {}
    lines: list[str] = []
    rows: list[Row] = []
    for line in note_lines(ws, con):
        if line.note not in texts or line.section not in EVIDENCE_SECTIONS:
            continue
        read = assay_text.matchable(research.body_of(line, known[line.note]))
        # The figures again in the unit the line's label or its table states, kept apart from its words.
        stated = "\n".join(filter(None, (read, scaled(read, units[line.note].get(line.line_no)) if line.kind != "heading" else "")))
        lines.append(stated)
        if line.kind != "heading" and assay_numbers.quantities(read, NOTES_POLICY):
            described = " ".join([read, line.heading, *headers[line.note].get(line.line_no, [])])
            rows.append(Row(assay_numbers.evidence(stated, policy=NOTES_POLICY), research.describing_words(described),
                            f"{line.note}:{line.line_no}", line.text, line.worked_out,
                            bool(line.keys) and line.basis == "row" and not line.worked_out,
                            frozenset(research.describing_words(" ".join([line.heading, *cells(line.text)[:1]])))
                            - MARKER_WORDS,
                            statements.entity_of([line.text, *chains[line.note].get(line.line_no, [])], entities)
                            if entities else "", tuple(headers[line.note].get(line.line_no, [])), line.heading,
                            frozenset(research.describing_words(" ".join([read, *headers[line.note].get(line.line_no, [])])))))
    return lines, rows


@dataclass
class FactBank:
    """What the notes give a draft to work from, read once for every draft judged."""
    # The figures the notes state, outside their Sources and Gaps and cautions sections.
    numbers: assay_numbers.Evidence
    # The web addresses the notes write, as `address` compares them, and their domains and emails as the assay reads them.
    addresses: set[str]
    links: set[str]
    # The fetched text of every source the notes cite, by address.
    sources: dict[str, str]
    # Hashes of each note's file and each source's text, for the seal.
    notes_digest: str
    sources_digest: str
    # Each line of the notes that states a figure, and the titles the notes give.
    rows: list[Row] = field(default_factory=list)
    titles: assay_titles.Held = field(default_factory=lambda: assay_titles.held_titles(""))
    # The companies whose SEC structured data the workspace loads (`sec_companies`).
    companies: frozenset[int] = frozenset()
    # The notes' worked-out figures that the facts as filed don't give to the place written (`filed`), by line.
    refiled: dict[str, list[filed.Refiled]] = field(default_factory=dict)
    # The notes a later note supersedes, each with the note that does (`[notes.superseded]`), of those read here.
    superseded: dict[str, str] = field(default_factory=dict)
    # The entities a draft's figure may be tied to (`[consistency] entities` and the SEC companies).
    entities: tuple[str, ...] = ()
    # The words of the notes outside their Sources and Gaps and cautions sections, and of their Sources lists, as a
    # quotation is looked for in them (`quotes.source_forms`).
    quotable: tuple[str, ...] = ()
    listed: tuple[str, ...] = ()
    # The words the notes quote, each quotation apart, as a draft's quotation is looked for in them.
    quoted: tuple[str, ...] = ()
    # The figures the notes' headings give, which no line binds.
    headed: assay_numbers.Evidence = field(default_factory=lambda: assay_numbers.evidence("", policy=NOTES_POLICY))
    _measured: dict[str, assay_numbers.Evidence] = field(default_factory=dict)
    _exact: dict[str, assay_numbers.Evidence] = field(default_factory=dict)
    _source_forms: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def source_forms(self, url: str) -> tuple[str, ...]:
        """A source's text as a quotation is looked for in it, read once."""
        if url not in self._source_forms:
            self._source_forms[url] = quotes.source_forms(self.sources[url])
        return self._source_forms[url]

    def measured(self, url: str) -> assay_numbers.Evidence:
        """A source's figures, read for the measured policy. A long filing takes a moment to read, so it's read once."""
        if url not in self._measured:
            self._measured[url] = assay_numbers.evidence(assay_text.matchable(self.sources[url]), policy=assay_numbers.MEASURED)
        return self._measured[url]

    def exact(self, url: str) -> assay_numbers.Evidence:
        """A source's figures as written, read as the notes' are, once."""
        if url not in self._exact:
            self._exact[url] = assay_numbers.evidence(assay_text.matchable(self.sources[url]), policy=NOTES_POLICY)
        return self._exact[url]


def fact_bank(ws: Workspace, con: sqlite3.Connection, paths: list[Path] | None = None) -> FactBank:
    """The notes, every one or those given, read as a draft's evidence."""
    paths = note_files(ws) if paths is None else paths
    names = [path.name for path in paths]
    entities = consistency.entities(ws)
    lines, rows = note_rows(ws, con, paths, entities)
    quotable, listed, headings = note_words(ws, con, names)
    elsewhere = quotes.not_sources(ws)
    quoted = [quote.text for path in paths
              for quote in quotes.find_quotes(path.name, path.read_text(encoding="utf-8-sig"), (), elsewhere)]
    body = "\n".join(lines)
    whole = "\n".join(path.read_text(encoding="utf-8-sig") for path in paths)
    sources: dict[str, str] = {}
    if names:
        held = research.Sources(ws, con)
        marks = ",".join("?" * len(names))
        for (url,) in con.execute(f"SELECT DISTINCT url FROM sources WHERE note_file IN ({marks}) ORDER BY url", names):  # noqa: S608
            text = held.text(url)
            if text is not None:
                sources[url] = text
    refiled: dict[str, list[filed.Refiled]] = {}
    try:
        for found in filed.refile(ws, con):
            refiled.setdefault(found.where, []).append(found)
    except WorkspaceError:
        pass  # A workspace rule `arithmetic` can't read: that command says so; the draft is judged without this.
    return FactBank(
        numbers=assay_numbers.evidence(body, policy=NOTES_POLICY),
        addresses={address(match.group(0)) for match in ADDRESS.finditer(whole)},
        links=assay_links.own_links(whole),
        sources=sources,
        notes_digest=assay_seal.value_digest({path.name: assay_seal.file_digest(path) for path in paths}),
        sources_digest=assay_seal.value_digest({url: assay_seal.digest(text.encode()) for url, text in sources.items()}),
        rows=rows,
        titles=assay_titles.held_titles(body),
        companies=sec_companies(ws),
        refiled=refiled,
        superseded={old: new for old, new in superseded(ws).items() if old in names},
        entities=entities,
        quotable=quotes.source_forms(quotable),
        listed=quotes.source_forms(listed),
        quoted=quotes.source_forms(QUOTED_APART.join(quoted)),
        headed=assay_numbers.evidence(assay_text.matchable(headings), policy=NOTES_POLICY),
    )


# What stands between two of the notes' quotations, so that no draft's quotation reads on from one into the next.
QUOTED_APART = "\n\u2016\n"


def note_words(ws: Workspace, con: sqlite3.Connection, names: list[str]) -> tuple[str, str, str]:
    """The words of the notes named that a quotation in a draft may be found in: those outside their Sources and Gaps and
    cautions sections, and those of their Sources lists, where a work's title stands; and their headings outside those
    sections, whose figures a rounding may take. A blockquote's marks are left out, so words it wraps over lines read on."""
    evidence: list[str] = []
    listed: list[str] = []
    headings: list[str] = []
    for line in note_lines(ws, con):
        if line.note in names and line.section != "gaps":
            (evidence if line.section in EVIDENCE_SECTIONS else listed).append(re.sub(r"^\s*>\s?", "", line.text))
            if line.kind == "heading" and line.section in EVIDENCE_SECTIONS:
                headings.append(line.text)
    return "\n".join(evidence), "\n".join(listed), "\n".join(headings)


def superseded(ws: Workspace) -> dict[str, str]:
    """The notes `[notes.superseded]` says a later note replaces, each with that note. Raises ValueError when either
    names no note in the notes folder: a misspelled name would otherwise say nothing."""
    given = ws.config().get("notes", {}).get("superseded", {})
    if not isinstance(given, dict) or not all(isinstance(new, str) for new in given.values()):
        raise ValueError(f"[notes.superseded] in {ws.config_path} must be a table: each note, with the note that supersedes it.")
    known = {path.name for path in note_files(ws)}
    for old, new in given.items():
        for name in (old, new):
            if name not in known:
                raise ValueError(f"[notes.superseded] in {ws.config_path} names {name!r}, which isn't a note in "
                                 f"{notes_folder(ws)}.")
        if old == new:
            raise ValueError(f"[notes.superseded] in {ws.config_path}: {old!r} can't supersede itself.")
    # A chain, run_1 to run_1a to run_1b, ends at the note nothing supersedes, which is the one a finding names.
    latest: dict[str, str] = {}
    for old in given:
        seen, at = [old], given[old]
        while at in given:
            if at in seen:
                raise ValueError(f"[notes.superseded] in {ws.config_path} makes a cycle: {' -> '.join([*seen, at])}.")
            seen.append(at)
            at = given[at]
        latest[old] = at
    return latest



# ---------------------------------------------------------------- the checks, each on one draft

# What a check found: the line, the verdict, the item as the draft writes it, and why.
Found = tuple[int, str, str, str]


def _line(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def draft_unit(body: str, found: Finding | assay_numbers.Quantity, units: dict[int, research.Stated]) -> str:
    """The unit a bare figure of a draft is in, as its own table or line label states it (`research.scale_at`), or ""
    for none: a cell 418.6 under "US$ millions" is in millions."""
    if found.kind != "number" or not research.BARE.fullmatch(found.text):
        return ""
    begins = body.rfind("\n", 0, found.start) + 1
    ends = body.find("\n", found.start)
    line = body[begins:ends if ends >= 0 else len(body)]
    return research.scale_at(line, units.get(_line(body, found.start)), found.start - begins, found.end - begins)


def read_in_unit(body: str, found: Finding | assay_numbers.Quantity, units: dict[int, research.Stated]
                 ) -> tuple[assay_numbers.Quantity | None, str]:
    """A bare figure of a draft read in the unit its own table or line label states, with that unit, as a cell (8.4)
    under "US$ millions" is 8.4 million to the hundred thousand; (None, "") when none is stated."""
    unit = draft_unit(body, found, units)
    read = [q for q in assay_numbers.quantities(f"{found.text} {unit}", NOTES_POLICY) if q.kind == "number"] if unit else []
    return (read[0], unit) if len(read) == 1 else (None, "")


def in_draft_unit(body: str, found: Finding, bank: FactBank, units: dict[int, research.Stated]) -> bool:
    """Whether a bare figure of a draft that the notes don't hold as written is one they hold in the unit the draft's
    own table or line label states, as a cell 418.6 under "US$ millions" is $418.6 million."""
    unit = draft_unit(body, found, units)
    return bool(unit) and not assay_numbers.number_findings(f"{found.text} {unit}", bank.numbers, NOTES_POLICY)


# A figure written to fewer digits than this is taken as a rounding of the notes only on a line that shares a describing
# word of its own with the sentence: a lone 7% rounds anything from 6.5% to 7.5%, so it must be the revenue change the
# sentence speaks of. Only a percentage, or a figure after a word of approximation (`APPROXIMATE`), is taken so: "7%"
# for a growth rate of 6.8% is how a sentence gives one, where "3 plants" isn't the notes' 2.7 of anything.
ROUNDED_FIGURES = 2
# A word saying a figure is approximate, just before it: "some 4,200", "about $810M". A number's trailing zeros after
# one are read as rounded, so "some 4,200" is 4,200 to the hundred and rounds 4,215, and "about $2.50" is $2.5 to the
# ten cents and rounds $2.48. Without one, 4,200 is read as written, to the unit. A word that gives a direction,
# "nearly", "over" or "almost", says more than a rounding does, so it isn't one.
APPROXIMATE = re.compile(r"(?:\b(?:about|around|roughly|approximately|approx\.|some|circa|an\s+estimated)|~)\s*[$€£]?\s*$", re.I)


def approximate(body: str, claim: assay_numbers.Quantity) -> tuple[assay_numbers.Quantity, int] | None:
    """A draft's figure as a rounding reads it, with how many digits it's given to, or None when it can't be one. After a
    word of approximation (`APPROXIMATE`) a number's trailing zeros are rounding, so "some 4,200" is to the hundred,
    two digits, and "about $2.50" to the ten cents, two digits (#81). A figure given to fewer than `ROUNDED_FIGURES`
    digits is one only as a percentage or after such a word, and only where it stands near enough the notes' figure
    (`too_far`). A figure in cents is read in whole units."""
    hedged = bool(APPROXIMATE.search(body, max(0, claim.start - 40), claim.start))
    digits = re.search(r"\d[\d,]*(?:\.\d+)?", claim.text)
    written = digits.group(0).replace(",", "") if digits else ""
    zeros = len(written) - len(written.rstrip("0")) if hedged and claim.kind == "number" and written else 0
    # A decimal's trailing zeros widen it no further than `ROUNDED_FIGURES` digits: "about 2.0" stays 2.0, as before.
    zeros = min(zeros, claim.figures - (ROUNDED_FIGURES if "." in written else 1)) if claim.figures else 0
    zeros = max(zeros, 0)
    # A figure in cents rounds in whole units, as the notes' figure in either form is held: "about 60 cents" is about
    # $0.6, and rounds the notes' $0.62 as "about $0.6" does (#77).
    if (whole := claim.whole()) is not None:
        claim = dataclasses.replace(claim, value=whole[0], amount=whole[1], exponent=whole[2], cents=False)
    read = dataclasses.replace(claim, exponent=claim.exponent + zeros) if zeros else claim
    figures = claim.figures - zeros
    if figures < ROUNDED_FIGURES and not (claim.kind == "percent" or hedged):
        return None
    return read, figures


# How far a figure given to one significant figure may stand from the notes' figure it rounds. It must round it, as
# `_rounded_in` finds, and a whole percent for a rate of 1% or more is held to that alone: "2%" is how a sentence gives
# 2.3%, "about 4%" 3.6%. Any other such figure, a count or an amount after a word of approximation, or a percentage for
# a rate under 1%, also stands within a tenth of the notes' figure, and a count or amount never at the halfway point
# between two roundings: "about 4,000" is 4,215 and "about 300" is 320, but "about 1,000" isn't 1,450, "rose 1%" isn't
# 0.6%, and 550 is as near "around 500" as "~600", so neither says it (#77). Such a figure is a warning, not a failure:
# "about 400" for 360 is a proper rounding a little more than a tenth off (#81).
ONE_FIGURE_SHARE = Decimal("0.1")


def too_far(claim: assay_numbers.Quantity, figures: int, given: Decimal, written: str = "") -> str:
    """Why a draft's figure, `written` so and given to `figures` significant figures, stands too far from the notes'
    figure it rounds to be taken for it (`ONE_FIGURE_SHARE`), or "". A figure given to two or more is held to its
    rounding alone."""
    if figures >= ROUNDED_FIGURES or claim.amount is None or not given:
        return ""
    if claim.kind == "percent" and abs(given) >= 1:
        return ""
    if claim.kind != "percent" and abs(claim.amount - given) == Decimal(5).scaleb(claim.exponent - 1):
        return (f"{_shown(given, claim.kind)} stands halfway between two figures given to one significant figure, and "
                f"{written} doesn't say which way it rounds: give it to two")
    if abs(claim.amount - given) > ONE_FIGURE_SHARE * abs(given):
        rate = " for a rate under 1%" if claim.kind == "percent" else ""
        return (f"a figure given to one significant figure{rate} is taken for one no more than {ONE_FIGURE_SHARE:.0%} "
                f"from it, and {written} is further")
    return ""


def _held_amounts(known: assay_numbers.Evidence, kind: str) -> tuple[Decimal, ...]:
    """The amounts evidence gives that a draft's figure of this kind, in whole units, may round: its percentages, or its
    numbers and its figures in cents, which `assay_numbers.evidence` holds in whole units, so "62 cents" and "$0.62"
    each round the notes' "62.4 cents" (#77)."""
    return known.percent_amounts if kind == "percent" else known.number_amounts + known.cents_amounts


def _rounded_in(known: assay_numbers.Evidence, claim: assay_numbers.Quantity) -> list[Decimal]:
    """Every figure the evidence gives that a draft's figure rounds, nearest first: what `assay_numbers.rounds` finds,
    and the others in its reach, as a line giving 4,215 for 2025 and 4,180 for 2024 gives two that "some 4,200" rounds."""
    if claim.amount is None or claim.spaced or claim.kind not in ("number", "percent"):
        return []
    slack = Decimal(5).scaleb(claim.exponent - 1)
    amount = claim.amount
    return sorted({given for given in _held_amounts(known, claim.kind) if abs(given - amount) <= slack},
                  key=lambda given: abs(given - amount))


def roundings_on(row: "Row", claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None, unit: str
                 ) -> list[tuple[Decimal, str]]:
    """Each figure a line of the notes gives that a draft's figure rounds, nearest first, as written (""), and then each
    it rounds read in the unit its draft's table states, with that unit (`rounded_on`)."""
    found = [(given, "") for given in _rounded_in(row.figures, claim)]
    return found + [(given, unit) for given in (_rounded_in(row.figures, in_unit) if in_unit is not None else [])
                    if (given, "") not in found]


def draft_move(body: str, claim: assay_numbers.Quantity) -> tuple[str, str] | None:
    """Which way a draft says its figure moved, as ("rise" or "fall", what says so): the sign it's written with, or
    else the word before it (`_direction_word`), unless that word judges the move rather than giving its way
    (`JUDGED_WORDS`): a loss that "improved" fell. None where neither says."""
    sign = _written_sign(body, claim.start)
    if sign:
        return ("fall" if sign == "-" else "rise"), sign
    sentence = sentence_at(body, claim.start)
    begins = body.find(sentence, max(0, claim.start - len(sentence)))
    word = _direction_word(sentence, claim.start - begins) if begins >= 0 else None
    return None if word is None or JUDGED_WORDS.fullmatch(word[1]) else word


def moves_at(row: "Row", claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None, given: Decimal) -> set[str]:
    """Which way a line of the notes says the figure a draft's figure rounds moved, at each place it gives it: "fall" or
    "rise" by its sign or else the word before it, and "" where neither says (`_moves_in_notes`)."""
    text = " ".join(row.text.split())
    moves = set()
    for at in _matching(text, claim, in_unit, given):
        sign = _written_sign(text, at)
        word = _direction_word(text, at) if not sign else None
        moves.add("fall" if sign == "-" else "rise" if sign == "+" else
                  word[0] if word and not JUDGED_WORDS.fullmatch(word[1]) else "")
    return moves


def named_otherwise(row: "Row", place: "Place", claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
                    given: Decimal) -> str:
    """What a prose line of the notes gives a figure for, where the clause it stands in names something and nothing the
    draft's sentence does: "Order intake" in "Order intake grew 8.9%, ahead of revenue", for a sentence about revenue.
    "" for a table row, a sentence that names nothing, or where a clause giving the figure names nothing or what the
    sentence does: "Revenue change: +6.8%" names it before the colon, so its clause is read as the line's."""
    if row.text.lstrip().startswith("|") or not place.words:
        return ""
    text = " ".join(row.text.split())
    named = []
    for at in _matching(text, claim, in_unit, given):
        begins = max((match.end() for match in CLAUSE_END.finditer(text, 0, at)), default=0)
        ends = next((match.start() for match in CLAUSE_END.finditer(text, at)), len(text))
        words = research.describing_words(CITATION.sub(" ", text[begins:ends]))
        if not words or set(words) & set(place.words):
            return ""
        named.append(" ".join(words.values()))
    return named[0] if named else ""


# How many describing words a line must share with a sentence before a rounding on it outweighs the same figure on a
# line about something else, or before a figure it gives in another form is taken to be the sentence's.
BOUND_WORDS = 2


def rounding(body: str, bank: FactBank, missing: list[Finding], units: dict[int, research.Stated] | None = None,
             refused: dict[Finding, tuple[str, bool, bool]] | None = None) -> dict[Finding, tuple[Decimal, str, str]]:
    """Each figure the notes don't hold as written that rounds one they give more exactly, at the same scale and to the
    precision the draft writes it to, on a line about what the sentence says and for its period (`binds`), with that
    figure, the unit the figure was read in and where the line is: 7.4% for the notes' 7.36%, as written (""). A bare
    figure that doesn't is read again in the unit its own table or label states, as `in_draft_unit` reads one, so a
    cell (8.4) under "US$ millions" rounds the notes' (8,437) in thousands ("million"). A figure inside a quotation is
    never a rounding: a quotation gives the words as they were said. Of the lines it rounds a figure on, the one whose
    figure's own clause names what the sentence does, then the one sharing most describing words with it, is taken.

    A rounding is held to the line's figure: never a fall the line gives as a rise, or the other way (`moves_at`), and
    for a figure given to one significant figure, never one too far from it (`too_far`). A worked-out line's input
    isn't a figure it gives (`working_input`). Where the line sharing most describing words with the sentence refuses
    a rounding for its period, its direction or its distance, a line sharing fewer that takes it is no support, unless
    that line gives its figure for the sentence's year and the other refuses it only for its year. A
    figure given to one digit, as `approximate` reads it, rounds only on a line that shares a describing word of its
    own with the sentence, and whose clause giving the figure names nothing else (`named_otherwise`), and never a
    heading's figure alone. A figure only a heading of the notes gives, which no line binds, rounds as written.

    Why each rounding that was found and not taken goes in `refused`, with whether a source's figure must hold the
    draft's as written to support it, and whether the refusal is plainly an error: where the notes give the figure it
    rounds for another period, the other way, or too far from it, a source giving that figure more exactly is no
    support, since it's the same figure (#77). Where the only rounding is on a line about something else, and a line
    about what the sentence names gives another figure, the reason names that one, and holds as strictly: 7% isn't
    the 6.4% the notes give for this.

    A refusal is plainly an error, and fails where `check_numbers` reports it, only on a line sharing a describing word
    with the sentence that gives the figure the other way, by a sign or a plain word of rise or fall, or for a year
    the sentence names as another, where neither side reads its year through a comparison, brackets, a split year, a
    sentence's opening or a heading (`year_read`, `Place.loosely`); and on a line giving it for another year, only
    where every refusal on that line is. Every other refusal, for distance, halfway, a line about something else, a
    sentence naming nothing, a period still to come or a looser reading of a year, is a warning that names the line
    and why, and says why it's only a warning: a writer may have rounded correctly where the rules can't tell, and a
    false failure costs more than a missed one (#81)."""
    claims = {(q.start, q.end): q for q in assay_numbers.quantities(body, NOTES_POLICY)}
    quoted = quoted_spans(body)
    refused = {} if refused is None else refused
    found: dict[Finding, tuple[Decimal, str, str]] = {}
    for finding in missing:
        written = claims.get((finding.start, finding.end))
        read_as = approximate(body, written) if written is not None else None
        if read_as is None:
            continue
        claim, figures = read_as
        short = figures < ROUNDED_FIGURES
        in_unit, unit = read_in_unit(body, finding, units or {})
        place = Place.at(body, claim.start)
        move = draft_move(body, claim)
        best: tuple[tuple[bool, int], Decimal, str, str] | None = None
        # Whether the line taken gives its figure for the year the sentence gives it.
        dated = False
        # The strict refusal on the line sharing most describing words with the sentence: how many it shares, why,
        # whether it's for the figure's period, and whether it's plainly an error.
        strict: tuple[int, str, bool, bool] = (-1, "", False, False)
        # How the line taken ranks against another sharing as many words (`_refusal_rank`).
        ranked: tuple[int, bool, bool] = (-1, False, False)
        loose = ""
        for row in bank.rows:
            shared = len(set(row.measures or row.labels) & set(place.words))
            # Each refusal on this line: why, whether it's for the figure's period, whether it's plainly an error, and
            # whether it gives the figure plainly the other way, which is plainly an error whatever else the line gives.
            refusals: list[tuple[str, bool, bool, bool]] = []
            for given, read in roundings_on(row, claim, in_unit, unit):
                if working_input(row, claim, in_unit, given):
                    continue
                shown = f"rounds {_shown(given, claim.kind)}, which the notes give"
                if inside(quoted, claim.start):
                    loose = loose or (f"{shown} at {row.where}, but it stands inside a quotation, which gives words as "
                                      f"they were said, so it isn't taken as a rounding")
                    continue
                reason, period = _unbinding(row, place, claim, in_unit, given)
                if reason:
                    if period:
                        why = "" if place.ahead else _loosely(shared, place, year_read(row, claim, in_unit, given))
                        refusals.append((f"{shown} {reason}{why}", True, not place.ahead and not why, False))
                    else:
                        loose = loose or f"{shown} {reason}"
                    continue
                if short and not shared:
                    loose = loose or (f"{shown} at {row.where}, but it shares no describing word with this sentence, and "
                                      "a figure given to one digit rounds only one the notes give for what its sentence names")
                    continue
                other = named_otherwise(row, place, claim, in_unit, given)
                if short and other:
                    loose = loose or (f"{shown} at {row.where}, but for {other}, which this sentence doesn't name, and a "
                                      "figure given to one digit rounds only one the notes give for what its sentence names")
                    continue
                if far := too_far(claim if not read or in_unit is None else in_unit, figures, given, finding.text):
                    refusals.append((f"{shown} at {row.where}, but {far}", False, False, False))
                    continue
                if move is not None and moves_at(row, claim, in_unit, given) == {"fall" if move[0] == "rise" else "rise"}:
                    said = f"says {move[1]!r}" if move[1] not in "+-" else f"writes it with {move[1]!r}"
                    why = "" if shared else _loosely(shared, place, "")
                    refusals.append((f"{shown} at {row.where}, but as a {'fall' if move[0] == 'rise' else 'rise'}, and "
                                     f"this sentence {said}{why}", False, not why, not why))
                    continue
                rank = (not other, shared)
                if best is None or rank > best[0]:
                    best = rank, given, read, row.where
                    dated = bool(place.years and figure_years(row, claim, in_unit, given) & place.years)
                refusals = []
                break
            # A line refuses plainly where it gives the figure plainly the other way, or where each of its refusals is
            # plain; else its first that isn't says why, as "about 4,000" for 2024 names the 4,450 the line gives for
            # 2024, not its 4,215 for 2025. "Rose 7% in 2025" is plainly wrong of "fell 6.8% in 2025 (2024: rose
            # 7.2%)", though the 7.2% is read through brackets (#81).
            decisive = next((found for found in refusals if found[3]), None)
            plainly = bool(refusals) and (decisive is not None or all(found[2] for found in refusals))
            if refusals and (standing := _refusal_rank(shared, refusals, plainly)) > ranked:
                refusal, for_period, _, _ = decisive or next(found for found in refusals if plainly or not found[2])
                strict, ranked = (shared, refusal, for_period, plainly), standing
        # A line that shares more describing words with the sentence than the one a rounding was found on, and refuses
        # it for its period, its direction or its distance, is the line the sentence speaks of: a looser line giving a
        # figure that rounds is no support (#77). Only a line giving its figure for the sentence's year outweighs one
        # refusing it for its period, since a line may share words with a sentence by chance, a year rarely.
        if best is not None and strict[1] and strict[0] > best[0][1] and not (strict[2] and dated):
            best = None
        if best is not None:
            found[finding] = best[1], best[2], best[3]
        elif strict[1]:
            refused[finding] = strict[1], True, strict[3]
        elif loose:
            # Where a line about what the sentence names gives another figure for its period, that's the figure the
            # sentence states wrongly, and a source giving one the draft's rounds is no support (#77).
            this = "" if inside(quoted, claim.start) else for_this(finding, claim, place, bank, in_unit)
            refused[finding] = (this or loose), bool(this), False
        elif not short and not inside(quoted, claim.start) and (headed := assay_numbers.rounds(bank.headed, claim)) is not None:
            found[finding] = headed, "", ""
    return found


def for_this(finding: Finding, claim: assay_numbers.Quantity, place: "Place", bank: FactBank,
             in_unit: assay_numbers.Quantity | None) -> str:
    """Why a draft's figure isn't the one the notes give for what its sentence names, where it rounds a figure only on
    lines about other things: of the lines about this, for its period, the one sharing most describing words with the
    sentence, then the one whose figure of the same kind stands nearest the draft's, with that figure: "7% doesn't
    round 6.4%, which the notes give at ...". "" where no such line gives one."""
    amount = claim.amount
    if amount is None or not place.words:
        return ""
    about = []
    for row in bank.rows:
        shared = len(set(row.measures or row.labels) & set(place.words))
        held = _held_amounts(row.figures, claim.kind)
        if not shared or not held or roundings_on(row, claim, in_unit, ""):
            continue
        given = min(held, key=lambda figure: abs(figure - amount))
        if not unbinding(row, place, claim, in_unit, given):
            about.append((shared, given, row))
    if not about:
        return ""
    _, given, row = min(about, key=lambda found: (-found[0], abs(found[1] - amount)))
    return (f"{finding.text} doesn't round {_shown(given, claim.kind)}, which the notes give at {row.where}, on a line "
            f"about what this sentence names")


# What puts a clause's figure in a period still to come: "next year", "the coming quarter", "in the years ahead".
AHEAD = re.compile(r"\b(?:next|coming|upcoming)\s+(?:\w+\s+)?(?:year|quarter|half|month|period)s?\b|"
                   r"\b(?:years?|quarters?|months?)\s+ahead\b|\bgoing forward\b", re.I)
# A year given as a figure's period: "in 2025", "for fiscal 2025", "2025's", "(2025)", "FY2025", "FY25". A year with no
# such word ("the 2026 annual report", "12 March 2026", "since 2019") is a date or a bound, not the period. "Over 2024"
# may be the year or the one a change is measured against, so it's a comparative (`COMPARATIVE`), not a period (#81).
PERIOD_YEAR = re.compile(r"\b(?:in|for|during|of|by|throughout)\s+(?:the\s+)?(?:(?:fiscal|financial|calendar)\s+(?:year\s+)?)?"
                         r"(?P<y>(?:19|20)\d\d)\b(?!-\d)|\b(?P<own>(?:19|20)\d\d)['’]s\b|\((?P<bracket>(?:19|20)\d\d)\)", re.I)
FISCAL_YEAR = re.compile(r"\bFY\s?['’]?(?P<y>(?:19|20)?\d\d)\b", re.I)
# What makes a clause about another period than the sentence's: "down from", "against", "the prior year", "a year earlier",
# "after a 4% fall", "having been 45%", "compares with 45%", "as opposed to", "over 2024", "respectively". Not the words
# of a measure's name, "profit before tax", "revenue from licences", nor a bound or an expectation, "more than 45%",
# "higher than expected" (#81).
_MEASURE_AFTER = r"(?!\s+(?:tax|interest|exceptional|one-off|minority|non-controlling|depreciation|amorti[sz]ation|costs|charges|items)\b)"
_MEASURE_FROM = "".join(rf"(?<!\b{word}\s)" for word in ("revenue", "revenues", "income", "sales", "proceeds", "earnings", "cash"))
COMPARATIVE = re.compile(r"\b(?:against|versus|vs|compar(?:e|es|ed|ing)|opposed|prior|previous(?:ly)?|preceding|earlier|last|"
                         r"ago|year-ago|following|having|had\s+been|reversing|respectively)\b"
                         rf"|{_MEASURE_FROM}\bfrom\b|\b(?:before|after)\b{_MEASURE_AFTER}"
                         r"|\bthan\b(?!\s+(?:expected|forecast|planned|budgeted|guided|anticipated)\b)"
                         r"(?:(?<!\bmore\sthan)(?<!\bless\sthan)(?<!\bfewer\sthan)|(?!\s*[$€£]?\s*\d))"
                         r"|\bover\s+(?:the\s+)?(?:(?:fiscal|financial|calendar)\s+(?:year\s+)?)?(?:19|20)\d\d\b", re.I)
# A list of figures read against a list of years in turn: "41% and 45% in 2025 and 2024 respectively". It gives no figure
# its year.
RESPECTIVELY = re.compile(r"\brespectively\b", re.I)
# A table's header naming the year its column's figures are measured against, not the year they're for: "Change vs
# 2024", "Growth on 2024". Its column gives no year (#81). "2025 growth" is growth in 2025.
AGAINST_YEAR = re.compile(r"\b(?:vs\.?|versus|on|over|against|compared\s+(?:with|to)|from|since)\s+(?:FY\s?['’]?)?"
                          r"(?:(?:19|20)\d\d|\d\d)\b", re.I)
# A bound set against another figure, "more than 45%", which isn't a comparative of its own but takes no year from the
# sentence's opening either: "In 2025, the margin was 41%, less than 45%" (#81).
BOUND_THAN = re.compile(r"\b(?:more|less|fewer)\s+than\b", re.I)
# A sentence opening on its period alone: "In 2025, the gross margin was 41%."
LEADING_YEAR = re.compile(r"^\W*(?:in|for|during)\s+(?:fiscal\s+)?(?P<y>(?:19|20)\d\d)\s*,", re.I)
# A sentence opening on a year, with or without a comma: "In 2024 management guided that ...". A year read from there
# alone may be when something was said rather than the figure's period, so it's never a plain reading (#81).
OPENING_YEAR = re.compile(r"^\W*(?:in|for|during)\s+(?:the\s+)?(?:(?:fiscal|financial|calendar)\s+(?:year\s+)?)?"
                          r"(?:19|20)\d\d\b(?!\s?[/–-]\s?\d)", re.I)
# How a figure's year is read, where it isn't read plainly from its own clause or table column: words to follow "the
# notes give that year" or "this sentence gives its year" (#81).
IN_BRACKETS = "in brackets"
IN_COMPARISON = "in a clause comparing it with another period"
AT_OPENING = "only at its opening"
IN_SPLIT_YEAR = "in a split year"
IN_TURN = "in a list read respectively"
IN_COMPARING_COLUMN = "in a column comparing it with another period"
IN_HEADING = "only in a heading"
# A comparative in brackets, as a UK report gives one: the 51.7 of "£48.2m (2024: £51.7m)", "(FY24: 13.3%)", "(31
# December 2024: £139.5m)" or "(2024 restated: £380.1m)" is for that year, read up to the figure, and the figure
# before it isn't.
_DAY = r"(?:(?:at|as\s+at)\s+)?(?:\d{1,2}\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+"
_NAMED = r"(?:{day})?(?P<y>(?:19|20)\d\d)(?:\s+restated)?|FY\s?['’]?(?P<fy>(?:19|20)?\d\d)"
OPENS_BRACKETED_YEAR = r"\((?:restated\s+)?(?:" + _NAMED.format(day=_DAY) + r")\s*:"
BRACKETED_YEAR = re.compile(OPENS_BRACKETED_YEAR + r"\s*[^()]*$", re.I)
OPENS_COMPARATIVE = re.compile(OPENS_BRACKETED_YEAR, re.I)
NAMED_YEAR = re.compile(r"(?:(?<![\w])(?P<y>(?:19|20)\d\d)(?:\s+restated)?|\bFY\s?['’]?(?P<fy>(?:19|20)?\d\d))\s*:", re.I)
# A year split over two, as a fiscal year that isn't a calendar one is written: "2024/25", "2024-25", "FY24/25". It
# could be read as either year, so it gives none, on either side (#77).
SPLIT_YEAR = re.compile(r"\bFY\s?['’]?\d\d(?:\d\d)?\s?[/–-]\s?\d\d(?:\d\d)?\b|"
                        r"(?<![\d/])(?:19|20)\d\d\s?[/–-]\s?(?:(?:19|20)\d\d|\d\d)\b(?![/–-]\d)", re.I)
# How far before a figure the bracket that makes it a comparative may open.
BRACKET_REACH = 40
# A heading's year that dates the notes rather than their figures: "compiled December 2026", "filed 2026", "since 2019".
NOT_PERIOD = re.compile(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december|"
                        r"since|until|filed|compiled|dated|published|updated|as of)\s+(?:\d{1,2}\s+)?(?:19|20)\d\d\b", re.I)


def years_in(text: str) -> set[str]:
    """The years a stretch of text gives as a figure's period (`PERIOD_YEAR`, `FISCAL_YEAR`), a split year aside
    (`SPLIT_YEAR`)."""
    text = SPLIT_YEAR.sub(" ", text)
    years = {next(value for value in match.groups() if value) for match in PERIOD_YEAR.finditer(text)}
    years |= {year if len(year) == 4 else "20" + year for year in (match.group("y") for match in FISCAL_YEAR.finditer(text))}
    return years


def column_years(text: str) -> set[str]:
    """The years a table's header cell names: any year, as "2025", "FY2025" or "FY25", a split year aside."""
    return set(YEAR.findall(SPLIT_YEAR.sub(" ", text))) | years_in(text)


def clause_period(text: str, at: int) -> tuple[frozenset[str], bool, str]:
    """The period a figure's clause gives it, as (its years, whether it speaks of a period still to come, and how its
    year is read where that isn't plainly: "" where it is). A clause naming two years gives no year, and a clause
    comparing with another period ("down from 45%", "45% the year before", one opened by "from", "against", "than" or
    "compared with") gives only the one it names itself on the figure's side of the comparing word: "from 41% in 2024"
    gives the 41% 2024, and "41% in 2025 compares with 45%" gives the 45% none. A sentence opening on its year ("In
    2025,") gives that year to a clause naming no year that doesn't compare, so "In 2025, revenue rose to £413m from
    £380m" gives the £380m no year (#77). A figure in a bracketed comparative, "(2024: £51.7m)", is that year's. A list
    read respectively gives no figure a year.

    A year is read plainly only from the figure's own clause, which neither compares nor names a split year, where the
    sentence doesn't open on it: a year read through a bracket, a comparison, a split year, or the sentence's opening
    alone, may not be the figure's, and no figure is failed on such a reading (#81)."""
    if bracketed := BRACKETED_YEAR.search(text, max(0, at - BRACKET_REACH), at):
        # Of "(2025: 12 sites; 2024: 10 sites)", the year named last before the figure.
        named = list(NAMED_YEAR.finditer(bracketed.group()))[-1]
        year = named.group("y") or named.group("fy")
        return frozenset({year if len(year) == 4 else "20" + year}), False, IN_BRACKETS
    plain = CITATION.sub(lambda cited: " " * len(cited.group()), text)
    opener = max(CLAUSE_BREAK.finditer(plain, 0, at), key=lambda match: match.end(), default=None)
    begins = opener.end() if opener else 0
    ends = min(next((match.start() for match in CLAUSE_BREAK.finditer(plain, at)), len(plain)),
               next((match.start() for match in OPENS_COMPARATIVE.finditer(text, at)), len(plain)))
    clause = plain[begins:ends]
    ahead = bool(AHEAD.search(clause))
    if RESPECTIVELY.search(plain):
        return frozenset(), ahead, IN_TURN
    years = years_in(clause)
    # The comparing words of the clause, and whether the word opening it compares ("from", "than", "against"), read in
    # the whole text so a word's neighbours count: "revenue from licences", "more than 45%".
    comparing = [match for match in COMPARATIVE.finditer(plain, begins, ends)]
    opens = opener is not None and any(match.start() < opener.end() for match in COMPARATIVE.finditer(plain, opener.start(), ends))
    if comparing or opens:
        # Only the years on the figure's side of the comparing word nearest it: after the last one before it, or
        # before the first one after it.
        before = [match for match in comparing if match.end() <= at]
        side = plain[before[-1].end():ends] if before else plain[begins:ends] if opens else plain[begins:comparing[0].start()]
        years = years_in(side)
        return (frozenset(years) if len(years) == 1 else frozenset()), ahead, IN_COMPARISON
    how = IN_SPLIT_YEAR if SPLIT_YEAR.search(clause) else ""
    # A clause that names a year of its own as no period, "the 2024 figure was £380m", takes none from the sentence, nor
    # does one setting a bound against another figure, though "than" may open it.
    bound = BOUND_THAN.search(plain, max(0, (opener.start() if opener else begins) - len("fewer ")), ends)
    if not years and not YEAR.search(SPLIT_YEAR.sub(" ", clause)) and not bound \
            and (leading := LEADING_YEAR.match(plain)) and leading.end() <= begins:
        return frozenset({leading.group("y")}), ahead, how or AT_OPENING
    if years and (opening := OPENING_YEAR.match(plain)) and opening.end() > begins \
            and not years_in(plain[opening.end():ends]):
        how = how or AT_OPENING
    return (frozenset(years) if len(years) == 1 else frozenset()), ahead, how


@dataclass(frozen=True)
class Place:
    """What a draft's sentence says about the figure at one place in it: the words that describe it, the year it gives
    as the figure's period, whether it speaks of a period still to come, and how that year is read where it isn't
    plainly from the figure's own clause or column (`clause_period`): through a comparison, brackets, a split year or
    the sentence's opening, which are too loose a reading to fail a figure on (#81)."""
    words: dict[str, str]
    years: frozenset[str]
    ahead: bool
    loosely: str = ""

    @classmethod
    def at(cls, body: str, at: int) -> "Place":
        """The place in a draft. Its words are its sentence's and, for a figure in a table, its column's header and the
        table's caption (`context_at`). Its period is its clause's (`clause_period`); in a table, its column header's
        year, or else, unless the header compares ("Prior year"), its row's first cell's or its caption's. A header
        naming the year its column is measured against ("Change vs 2024") gives none, nor does a cell's figure in
        brackets after another, "41% (45%)", which is a comparative."""
        words = research.describing_words(context_at(body, at))
        start = body.rfind("\n", 0, at) + 1
        end = body.find("\n", at)
        row = body[start:len(body) if end < 0 else end]
        if row.lstrip().startswith("|"):
            lines = body[:start].splitlines()
            above = len(lines)
            while above and lines[above - 1].lstrip().startswith("|"):
                above -= 1
            header = cells(lines[above]) if above < len(lines) else []
            column = row[:at - start].count("|") - 1
            named = header[column] if 0 <= column < len(header) else ""
            caption = next((line for line in reversed(lines[max(0, above - CAPTION_REACH):above]) if line.strip()), "")
            # A table's measure may stand in any header cell ("| Gross margin | 2025 | Prior year |").
            words = {**words, **research.describing_words(" ".join(header))}
            split = IN_SPLIT_YEAR if SPLIT_YEAR.search(" ".join((named, row, caption))) else ""
            opens = row.rfind("|", 0, at - start) + 1
            if _bracketed_in_cell(row[opens:], at - start - opens):
                return cls(words, frozenset(), False, IN_BRACKETS)
            years = column_years(named)
            if years and AGAINST_YEAR.search(named):
                return cls(words, frozenset(), False, IN_COMPARING_COLUMN)
            if years or COMPARATIVE.search(named):
                return cls(words, frozenset(years) if len(years) == 1 else frozenset(), False,
                           IN_COMPARING_COLUMN if COMPARATIVE.search(named) else split)
            if (year := _row_year(row)) is not None:
                return cls(words, frozenset({str(year)}), False, split)
            named_years = years_in(caption)
            return cls(words, frozenset(named_years) if len(named_years) == 1 else frozenset(), bool(AHEAD.search(caption)),
                       split)
        sentence = sentence_at(body, at)
        begins = body.find(sentence, max(0, at - len(sentence)))
        return cls(words, *clause_period(sentence, at - begins))


def _matched(text: str, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
             given: Decimal | None = None) -> list[assay_numbers.Quantity]:
    """Each figure a stretch of the notes gives that a draft's figure rounds, as written or in a scale; or, with the
    figure given, each that is that figure, which a line giving two that round it tells apart."""
    def gives(q: assay_numbers.Quantity, scale: str) -> bool:
        read = assay_numbers.evidence(q.text + scale, policy=NOTES_POLICY)
        if given is not None:
            return given in _held_amounts(read, claim.kind)
        return any(assay_numbers.rounds(read, wanted) is not None for wanted in (claim, in_unit) if wanted is not None)
    return [q for q in assay_numbers.quantities(text, NOTES_POLICY) if any(gives(q, scale) for scale in SCALES)]


def _matching(text: str, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
              given: Decimal | None = None) -> list[int]:
    """Where a stretch of the notes gives a figure that a draft's figure rounds, or the figure given (`_matched`)."""
    return [q.start for q in _matched(text, claim, in_unit, given)]


# An operator between two figures, as a working writes its sum: "139.5 - 122.7", "551.1 / 12".
# An operator after a figure written with a scale, "£139.5m - ", counts too.
OPERATOR_BEFORE = re.compile(r"(?:[\d%)]|\d\s?(?:[mkb]|bn|mn))\s*[-+−×*/÷]\s*$", re.I)
OPERATOR_AFTER = re.compile(r"\s*[-+−×*/÷]\s*[(\d$€£¥]")


def working_input(row: Row, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
                  given: Decimal | None = None) -> bool:
    """Whether a worked-out line of the notes gives a draft's figure, or the figure given, only as an input of its
    working, a figure beside an operator ("| Net debt reduction, £m | 16.8 | 139.5 - 122.7 |"): the line says what
    the working takes, not what the figure was, nor for which year, so it's no line giving it for the draft's sentence
    (#77). A line not worked out, or one that gives it anywhere else, gives it."""
    if not row.worked_out:
        return False
    found = _matched(row.text, claim, in_unit, given)
    return bool(found) and all(OPERATOR_BEFORE.search(row.text, 0, q.start) or OPERATOR_AFTER.match(row.text, q.end)
                               for q in found)


def figure_years(row: Row, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
                 given: Decimal | None = None, headed: bool = True) -> frozenset[str]:
    """The year a line of the notes gives the figure a draft's figure rounds for, or the figure given, or none where it
    doesn't say. In a table, the header of the column whose cell holds it, or else, unless that header compares ("Prior
    year"), the row's first cell when that's a year; a header naming the year its column is measured against ("Change
    vs 2024"), or a cell holding it in brackets after another figure ("41.2% (44.9%)"), gives none. In prose, the
    figure's clause's year (`clause_period`), or else, with `headed`, on a line that compares with no other period, the
    one year its heading names as a period, not a date ("Results 2025", not "compiled December 2026"). A figure inside
    brackets that name a year, "(31 December 2024: £139.5m)", never takes its heading's year, nor does any figure where
    a split year ("2024/25") is the heading's."""
    if row.text.lstrip().startswith("|"):
        row_cells = cells(row.text)
        years: set[str] = set()
        compares = False
        for column, cell in enumerate(row_cells[1:], 1):
            if column < len(row.header) and (places := _matching(cell, claim, in_unit, given)):
                named = column_years(row.header[column])
                if named and AGAINST_YEAR.search(row.header[column]) or all(_bracketed_in_cell(cell, at) for at in places):
                    compares = True
                    continue
                years |= named
                compares = compares or bool(COMPARATIVE.search(row.header[column]))
        if years or compares:
            return frozenset(years) if len(years) == 1 else frozenset()
        first = row_cells[0] if row_cells else ""
        return frozenset({first}) if YEAR.fullmatch(first) else frozenset()
    places = _matching(row.text, claim, in_unit, given)
    read = [clause_period(row.text, at) for at in places]
    stated = {year for years, _, _ in read for year in years}
    if stated:
        return frozenset(stated) if len(stated) == 1 and all(years for years, _, _ in read) else frozenset()
    if not headed or COMPARATIVE.search(CITATION.sub(" ", row.text)) or any(_in_dated_bracket(row.text, at) for at in places):
        return frozenset()
    if SPLIT_YEAR.search(row.heading):
        return frozenset()
    heading = set(YEAR.findall(NOT_PERIOD.sub(" ", CITATION.sub(" ", row.heading)))) | years_in(row.heading)
    return frozenset(heading) if len(heading) == 1 else frozenset()


def year_read(row: Row, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
              given: Decimal | None = None) -> str:
    """How a line of the notes gives the year of the figure a draft's figure rounds, or of the figure given, where it
    doesn't plainly, from its own table column or clause (`figure_years`): "" where it does. Brackets naming a year
    ("(2024: £51.7m)"), a comparison ("against 6.54% in 2024"), a column that compares ("Prior year"), a sentence's
    opening ("In 2024 management guided that ..."), a split year anywhere on the line ("2024/25") or a heading are each
    too loose a reading to fail a rounding on (#81)."""
    if SPLIT_YEAR.search(" ".join((row.text, *row.header))):
        return IN_SPLIT_YEAR
    if row.text.lstrip().startswith("|"):
        for column, cell in enumerate(cells(row.text)[1:], 1):
            if column < len(row.header) and _matching(cell, claim, in_unit, given) \
                    and (COMPARATIVE.search(row.header[column]) or AGAINST_YEAR.search(row.header[column])):
                return IN_COMPARING_COLUMN
    else:
        for at in _matching(row.text, claim, in_unit, given):
            if _in_dated_bracket(row.text, at):
                return IN_BRACKETS
            if how := clause_period(row.text, at)[2]:
                return how
    return "" if figure_years(row, claim, in_unit, given, headed=False) else IN_HEADING


def _bracketed_in_cell(cell: str, at: int) -> bool:
    """Whether the place in a table's cell stands in brackets after another figure, as a comparative does: the 45% of
    "41% (45%)"."""
    opens = cell.rfind("(", 0, at)
    return opens >= 0 and ")" not in cell[opens:at] and bool(re.search(r"\d", cell[:opens]))


def _in_dated_bracket(text: str, at: int) -> bool:
    """Whether the place in a line stands inside brackets that name a year anywhere: "(31 December 2024: £139.5m)",
    "(£139.5m at 31 December 2024)"."""
    opens = text.rfind("(", 0, at)
    if opens < 0 or ")" in text[opens:at]:
        return False
    closes = text.find(")", at)
    return bool(YEAR.search(text, opens, len(text) if closes < 0 else closes))


def _refusal_rank(shared: int, refusals: list[tuple[str, bool, bool, bool]], plainly: bool) -> tuple[int, bool, bool]:
    """How a line refusing a rounding ranks as the line a sentence speaks of, against others refusing it: the one
    sharing most describing words with the sentence; of those sharing as many, one refusing a figure it may give for
    the sentence's year, too far or the other way, over one giving it only for another year; and then, of lines
    refusing it only for another year, one giving that year plainly, which bears on the sentence where a year read
    through brackets doesn't, and of the others, one whose refusal isn't plainly an error, as a line giving the
    sentence's year a figure too far from it is a warning beside a line giving another year's (#81)."""
    bears = any(not for_period for _, for_period, _, _ in refusals)
    return shared, bears, plainly != bears


def _loosely(shared: int, place: Place, how: str) -> str:
    """Why a refused rounding is only a warning, to follow the reason it's refused, or "" where it's plainly an error:
    the line shares no describing word with the sentence, or the notes (`year_read`, given as `how`) or the sentence
    (`Place.loosely`) read the figure's year loosely (#81)."""
    if not shared:
        return "; this sentence shares no describing word with that line, so this is a warning"
    if how:
        return f"; the notes give that year {how}, so this is a warning"
    if place.loosely:
        return f"; this sentence gives its year {place.loosely}, so this is a warning"
    return ""


def _unbinding(row: Row, place: Place, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
               given: Decimal | None = None) -> tuple[str, bool]:
    """`unbinding`, with whether the reason is the figure's period."""
    words = row.measures or row.labels
    if place.words and words and not set(words) & set(place.words):
        return f"at {row.where}, on a line about something else: it shares no describing word with this sentence", False
    years = figure_years(row, claim, in_unit, given)
    if years and place.ahead:
        return f"for {', '.join(sorted(years))} at {row.where}, but this sentence speaks of a period still to come", True
    if years and place.years and not years & place.years:
        return f"for {', '.join(sorted(years))} at {row.where}, not for {', '.join(sorted(place.years))}", True
    return "", False


def unbinding(row: Row, place: Place, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
              given: Decimal | None = None) -> str:
    """Why a draft's figure, as its sentence places it, isn't a rounding of the figure a line of the notes gives (the
    figure given, or any it rounds there), or "" when it may be: the line must share a describing word of its own (not
    its heading's alone) with the sentence, and give the figure for the sentence's period. Where either side has no
    describing word, or the line doesn't say the figure's year, there's nothing to tell them apart, and it binds. A
    sentence giving a year binds only a figure of that year; one speaking of a period still to come ("next year") binds
    no figure the notes give for a stated year."""
    return _unbinding(row, place, claim, in_unit, given)[0]


def binds(row: Row, place: Place, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None,
          given: Decimal | None = None) -> bool:
    """Whether a draft's figure may be a rounding of the figure a line of the notes gives (`unbinding`)."""
    return not unbinding(row, place, claim, in_unit, given)


# Where a block of Markdown starts, inside a paragraph's run of lines: a blank line, a heading, a list item, a table row
# or a quotation.
BLOCK_BREAK = re.compile(r"\n(?=[ \t]*(?:\n|#|[-*+][ \t]|\||>|\d+[.)][ \t]))")
QUOTE_MARK = re.compile("[\"“”]")


def without_inch_marks(text: str) -> str:
    """A draft with each double quote mark that closes no quotation and stands after a digit, as in a 12" arm, 5'10" or
    51°30'26"N, written as a space: an inch or a second, not a quotation mark. Marks pair within a block of Markdown."""
    out = list(text)
    at = 0
    for block in BLOCK_BREAK.split(text):
        start = text.find(block, at)
        opened = False
        for match in QUOTE_MARK.finditer(block):
            place = start + match.start()
            if not opened and match.group() != "“" and place and text[place - 1].isdigit():
                out[place] = " "
                continue
            opened = not opened if match.group() == '"' else match.group() == "“"
        at = start + len(block)
    return "".join(out)


def quoted_spans(body: str) -> list[tuple[int, int]]:
    """Where a draft quotes: each run in double quotes within a block of Markdown, and each line of a blockquote other
    than a callout ("> [!NOTE]"). Code and inch marks (`without_inch_marks`) are left out."""
    plain = without_inch_marks(quotes.CODE_SPAN.sub(lambda match: " " * len(match.group(0)), body))
    spans = []
    at = 0
    for block in BLOCK_BREAK.split(plain):
        start = plain.find(block, at)
        if block.lstrip("\n").lstrip().startswith(">"):
            if not re.match(r"\s*>\s*\[!", block.lstrip("\n")):
                spans.append((start, start + len(block)))
        else:
            spans += [(start + match.start(), start + match.end()) for match in quotes.INLINE.finditer(block)]
        at = start + len(block)
    return spans


def inside(spans: list[tuple[int, int]], at: int) -> bool:
    return any(start <= at < end for start, end in spans)


def _shown(amount: Decimal, kind: str) -> str:
    """A figure of the notes as a finding names it: 7.36%, or 37600000."""
    text = format(amount.normalize(), "f")
    return text + ("%" if kind == "percent" else "")


def without_cited_years(body: str) -> str:
    """`body` with the lettered year of each in-text citation, as in (Acme Ltd. 2024k), written as blank space of its
    length: a work's label, not a figure. Everything else keeps its place, so line numbers and offsets hold."""
    return CITATION.sub(lambda cited: CITED_YEAR.sub(lambda year: " " * len(year.group()), cited.group()), body)


def check_numbers(draft: str, bank: FactBank) -> Iterator[Found]:
    """Each figure the notes don't hold exactly: a pass, labelled, when it rounds a figure they give more exactly; a
    warning when a cited source holds it as measured; else a failure. A bare figure in a draft's table or after a label
    that states a unit passes when the notes hold it in that unit. A citation's lettered year isn't a figure."""
    body = without_cited_years(assay_text.matchable(draft))
    units = research.stated_units(body)
    missing = [found for found in assay_numbers.number_findings(body, bank.numbers, NOTES_POLICY)
               if not in_draft_unit(body, found, bank, units)]
    refused: dict[Finding, tuple[str, bool, bool]] = {}
    rounded = rounding(body, bank, missing, units, refused)
    for found, (given, unit, where) in rounded.items():
        read = f"read in {unit}s, as its table or label states, it " if unit else ""
        yield (_line(body, found.start), PASS, found.text,
               f"{found.kind} {found.value}: {read}rounds {_shown(given, found.kind)}, which the notes give "
               + (f"at {where}" if where else "in a heading"))
    missing = [found for found in missing if found not in rounded]
    support: dict[Any, str] = {}
    remaining = list(missing)
    for url in bank.sources:
        if not remaining:
            break
        unheld = {(found.start, found.end) for found in assay_numbers.number_findings(body, bank.measured(url), assay_numbers.MEASURED)}
        support.update({found: url for found in remaining if (found.start, found.end) not in unheld})
        remaining = [found for found in remaining if found not in support]
    claims = {(q.start, q.end): q for q in assay_numbers.quantities(body, NOTES_POLICY)}
    for found in missing:
        said = f"{found.kind} {found.value}: "
        claim = claims.get((found.start, found.end))
        sentence = sentence_at(body, found.start)
        if found.kind == "multiple" and HYPOTHETICAL.search(sentence):
            yield (_line(body, found.start), PASS, found.text,
                   said + "a multiple in a conditional sentence, the draft's own what-if, not a claim about the world")
            continue
        as_filed = as_filed_at(body, claim, bank) if claim is not None else None
        if as_filed:
            yield _line(body, found.start), WARN, found.text, said + as_filed
            continue
        # A source that gives the figure as the draft writes it, which a finding may say holds it as written.
        written = next((url for url in bank.sources if claim is not None
                        and assay_numbers.holds(bank.exact(url), claim, NOTES_POLICY)), None) if found in support else None
        if found in refused:
            why, strict, plain = refused[found]
            # Where the notes give the figure it rounds for another period, the other way or too far, or give another
            # for what the sentence names, a source's figure that it rounds is that one: only a source giving it as
            # the draft writes it is support (#77). A refused rounding is a warning unless it's plainly wrong (#81).
            also = (f"; a source they cite holds it as written ({written})" if written else
                    "" if strict or found not in support else f"; a source they cite gives a figure it may round ({support[found]})")
            yield _line(body, found.start), FAIL if plain and not also else WARN, found.text, said + why + also
            continue
        home = held_otherwise(bank, claim, research.describing_words(sentence)) if claim else None
        if home is not None:
            # The line the figure comes from, most likely, is a better pointer than a source that happens to hold it.
            also = (f"; a source they cite holds it as written ({written})" if written else
                    f"; a source they cite gives it in another form ({support[found]})" if found in support else "")
            yield (_line(body, found.start), WARN if found in support else FAIL, found.text,
                   said + otherwise(home, sentence, found.text) + also)
        elif found in support:
            yield (_line(body, found.start), WARN, found.text,
                   said + f"supported by a source, not by the notes ({support[found]})")
        elif bank.sources:
            yield _line(body, found.start), FAIL, found.text, said + "not in the notes, nor in the text of a source they cite"
        else:
            yield _line(body, found.start), FAIL, found.text, said + "not in the notes, and no source they cite has been fetched"
    filed: set[int] = set()
    yield from unbound(body, bank, {found.start for found in missing}, units, filed)
    yield from another_year(body, bank, {found.start for found in missing}, units)
    yield from qualifiers(body, bank)
    yield from outdated(body, bank, {found.start for found in missing})
    yield from about_another(body, bank, {found.start for found in missing} | filed)


def _holding(bank: FactBank, claim: assay_numbers.Quantity) -> list[Row]:
    """The lines of the notes that give a figure, as written."""
    return [row for row in bank.rows if assay_numbers.holds(row.figures, claim, NOTES_POLICY)]


def _note(row: Row) -> str:
    return row.where.rsplit(":", 1)[0]


def outdated(body: str, bank: FactBank, missing: set[int]) -> Iterator[Found]:
    """Each figure of the draft that only notes a later note supersedes give (`[notes.superseded]`): a warning, since
    the later note may have narrowed or changed what the figure says. A figure a current note gives too is left alone."""
    if not bank.superseded:
        return
    for claim in assay_numbers.quantities(body, NOTES_POLICY):
        if claim.start in missing or claim.kind not in ("number", "percent", "multiple"):
            continue
        holding = _holding(bank, claim)
        if holding and all(_note(row) in bank.superseded for row in holding):
            old = sorted({_note(row) for row in holding})
            by = sorted({bank.superseded[name] for name in old})
            yield (_line(body, claim.start), WARN, claim.text,
                   f"{claim.kind} {claim.form()}: superseded: only in {', '.join(old)}, which {', '.join(by)} "
                   f"supersede{'s' if len(by) == 1 else ''}; check it against the later note")


# Where a name is code or part of a path, not a mention: inside backticks, or in a run of characters with a slash.
IN_CODE = re.compile(r"`[^`\n]*`|\S+")


def _named_in(text: str, entities: tuple[str, ...]) -> list[tuple[int, str]]:
    """Each place a text names one of the entities, as (where, which), leaving out code and paths: `numpy/core.py`
    and `scipy.sparse.linalg` in backticks name a file and a module, not whose figure a sentence gives."""
    plain = IN_CODE.sub(lambda match: " " * len(match.group(0)) if match.group(0).startswith("`")
                        or "/" in match.group(0) or "\\" in match.group(0) else match.group(0), text)
    return sorted((match.start(), entity) for entity in entities
                  for match in re.finditer(rf"(?<![\w-]){re.escape(entity)}(?![\w-]|\.\w)", plain))


# Where a clause ends inside a sentence: a comma, semicolon, colon or dash between words, or a word that sets one
# thing against another: "Alpha's margin of 41.2% beat Beta's 37.5%".
CLAUSE_END = re.compile(r"[;:,]\s|\s[–—-]\s|\b(?:against|versus|vs\.?|than|while|whereas|beat|beats|trailed|trails|"
                        r"outpaced|compared (?:with|to))\s", re.I)


# Where a figure's clause ends, for its period: as for its entity (`CLAUSE_END`), and at "and", "but", "from" and "though".
CLAUSE_BREAK = re.compile(CLAUSE_END.pattern + r"|\s(?:and|but|from|though|although)\s", re.I)


def entity_at(body: str, at: int, entities: tuple[str, ...]) -> str:
    """The entity a draft ties the figure at `at` to. Its clause is read first: the one entity it names, or of several,
    the one named nearest the figure, as in "against 8% of pandas's and 12% of numpy's". A clause that names none
    leaves it to the sentence, which must name one only. In a table row that names none, its column's header and the
    caption above the table are read too. "" when nothing names one, or two could."""
    sentence = sentence_at(body, at)
    start = body.find(sentence, max(0, at - len(sentence)))
    here = at - start
    begins = max((match.end() for match in CLAUSE_END.finditer(sentence, 0, here)), default=0)
    ends = next((match.start() for match in CLAUSE_END.finditer(sentence, here)), len(sentence))
    named = [(place + begins, entity) for place, entity in _named_in(sentence[begins:ends], entities)]
    if named:
        ranked = sorted((abs(place - here), entity) for place, entity in named)
        if len(ranked) > 1 and ranked[0][0] == ranked[1][0] and ranked[0][1] != ranked[1][1]:
            return ""
        return ranked[0][1]
    whole = {entity for _, entity in _named_in(sentence, entities)}
    if whole:
        return whole.pop() if len(whole) == 1 else ""
    context = context_at(body, at)
    return statements.entity_of([context[len(sentence):]], entities) if context != sentence else ""


def about_another(body: str, bank: FactBank, missing: set[int]) -> Iterator[Found]:
    """Each figure of the draft that its sentence ties to one entity, such as a company or a repo, where the notes give
    it only on lines about another entity or about none: a warning, since a figure the notes hold for something else
    is no evidence for this. A figure too short to say anything, as `unbound` judges one, is left alone."""
    if not bank.entities:
        return
    for claim in assay_numbers.quantities(body, NOTES_POLICY):
        if (claim.start in missing or claim.kind not in ("number", "percent")
                or claim.figures < (research.PERCENT_FIGURES if claim.kind == "percent" else 3)):
            continue
        entity = entity_at(body, claim.start, bank.entities)
        holding = _holding(bank, claim)
        if not entity or not holding or any(row.entity == entity for row in holding):
            continue
        as_filed = as_filed_at(body, claim, bank)
        if as_filed:
            yield _line(body, claim.start), WARN, claim.text, f"{claim.kind} {claim.form()}: {as_filed}"
            continue
        others = sorted({row.entity for row in holding if row.entity})
        given = (f"on lines about {', '.join(others)}" + (" or about no one entity" if any(not row.entity for row in holding) else "")
                 if others else "only on lines about no one entity")
        yield (_line(body, claim.start), WARN, claim.text,
               f"{claim.kind} {claim.form()}: given here for {entity}, but the notes give it {given}, never on a line "
               f"about {entity}. Nearest: {nearest(holding, sentence_at(body, claim.start), claim.text)}")


def rounded_on(row: Row, claim: assay_numbers.Quantity, in_unit: assay_numbers.Quantity | None, unit: str
               ) -> tuple[Decimal | None, str]:
    """The figure a line of the notes gives that a draft's figure rounds, as written, or else read in the unit its
    draft's table states, with that unit ("" as written); (None, "") for none."""
    given = assay_numbers.rounds(row.figures, claim)
    if given is not None:
        return given, ""
    given = assay_numbers.rounds(row.figures, in_unit) if in_unit is not None else None
    return (given, unit) if given is not None else (None, "")


def held_otherwise(bank: FactBank, claim: assay_numbers.Quantity, words: dict[str, str]) -> Row | None:
    """The line of the notes about what a draft's sentence says (`BOUND_WORDS` describing words in common, the most
    first) that gives its figure only in another form: bare, in a table or line that states no unit, or written
    another way, as the measured policy reads a source. It's the line to give the unit on. None when there's none."""
    about = [(shared, row) for row in bank.rows if (shared := len(set(row.labels) & set(words))) >= BOUND_WORDS
             and assay_numbers.holds(row.figures, claim, assay_numbers.MEASURED)]
    return max(about, key=lambda found: found[0])[1] if about else None


def otherwise(row: Row, sentence: str, figure: str) -> str:
    """What a finding says of a figure the notes give only in another form, on a line about the same thing."""
    return (f"the notes give it only in another form, or in no unit they state, on a line about this: "
            f"{nearest([row], sentence, figure)}. State its unit there, in the line's label or its table's first cell "
            f"or a heading above it, or write it there as the draft does")


# Where a sentence ends: at a full stop, question or exclamation mark before a space, or where a new Markdown block
# starts (a blank line, a heading, a list item, a table row or a quotation). A paragraph wrapped over several lines is
# still one run of sentences, so a line break inside it ends nothing.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n(?=[ \t]*(?:\n|#|[-*+][ \t]|\||>|\d+[.)][ \t]))")


def sentence_at(text: str, at: int) -> str:
    """The sentence of a text that holds the place given."""
    start, end = 0, len(text)
    for match in SENTENCE_END.finditer(text):
        if match.end() <= at:
            start = match.end()
        elif match.start() > at:
            end = match.start()
            break
    return text[start:end]


def unbound(body: str, bank: FactBank, missing: set[int], units: dict[int, research.Stated] | None = None,
            filed: set[int] | None = None) -> Iterator[Found]:
    """Each figure the notes hold, where every line holding it shares no word with the draft's sentence. A figure too
    short to say anything, as `check` judges one, and a sentence or line with no word that describes a figure, have
    nothing to compare, so neither is warned about. A bare figure in a draft's table that states its unit is held, and
    rounded, in that unit too (`read_in_unit`), on a line for the sentence's period (`binds`). A figure that is a
    working's copy as the facts as filed give it (`as_filed_at`) is warned of for that, once, and its start is added
    to `filed`."""
    quoted = quoted_spans(body)
    for claim in assay_numbers.quantities(body, NOTES_POLICY):
        if (claim.start in missing or claim.kind not in ("number", "percent")
                or claim.figures < (research.PERCENT_FIGURES if claim.kind == "percent" else 3)):
            continue
        words = research.describing_words(sentence_at(body, claim.start))
        in_unit, unit = read_in_unit(body, claim, units or {})
        holding = [row for row in bank.rows if assay_numbers.holds(row.figures, claim, NOTES_POLICY)
                   or in_unit is not None and assay_numbers.holds(row.figures, in_unit, NOTES_POLICY)]
        # One describing word in common binds a figure to a line. Asking two of a figure as short as 4.5% was tried on a
        # report a reviewer had read: it added many warnings, and none was an error the reviewer had found.
        if not words or not holding or any(not row.labels or set(row.labels) & set(words) for row in holding):
            continue
        # The same figure on a line about something else, and a more exact one on a line about this: 8.5% where the
        # notes give 8.54% for what the sentence names and 8.5% for another thing. It's that rounding. One word in
        # common is too easily chance for a figure as short as 4.5%, so the line must share two with the sentence.
        about = []
        place = Place.at(body, claim.start)
        rounds = claim.figures >= ROUNDED_FIGURES and not inside(quoted, claim.start)
        move = draft_move(body, claim) if rounds else None
        against = {"rise": "fall", "fall": "rise"}.get(move[0]) if move else None
        for row in bank.rows if rounds else []:
            if len(set(row.labels) & set(words)) >= BOUND_WORDS:
                given, read = rounded_on(row, claim, in_unit, unit)
                if (given is not None and binds(row, place, claim, in_unit, given)
                        and not (against and moves_at(row, claim, in_unit, given) == {against})):
                    about.append((row, given, read))
        about.sort(key=lambda found: -len(set(found[0].labels) & set(words)))
        if about:
            row, given, read = about[0]
            said = f"read in {read}s, as its table or label states, it " if read else ""
            yield (_line(body, claim.start), PASS, claim.text,
                   f"{claim.kind} {claim.form()}: {said}rounds {_shown(given, claim.kind)}, which the notes give at {row.where}")
            continue
        as_filed = as_filed_at(body, claim, bank)
        if as_filed:
            # The figure the notes give elsewhere for something else is a coincidence; the working's is the reason.
            if filed is not None:
                filed.add(claim.start)
            yield _line(body, claim.start), WARN, claim.text, f"{claim.kind} {claim.form()}: {as_filed}"
            continue
        home = held_otherwise(bank, claim, words)
        if home is not None:
            yield (_line(body, claim.start), WARN, claim.text,
                   f"{claim.kind} {claim.form()}: in the notes as written only on lines about other things, and "
                   + otherwise(home, sentence_at(body, claim.start), claim.text))
            continue
        yield (_line(body, claim.start), WARN, claim.text,
               f"{claim.kind} {claim.form()}: in the notes, but only on lines about other things, none of whose words "
               f"this sentence uses, so it may be a figure for something else. Nearest: "
               f"{nearest(holding, sentence_at(body, claim.start), claim.text)}")


def another_year(body: str, bank: FactBank, missing: set[int], units: dict[int, research.Stated] | None = None
                 ) -> Iterator[Found]:
    """Each figure the notes hold as written that the draft gives for a year, where every line holding it about what
    the sentence names (`unbinding`'s words) gives it for another year: a warning, since it's likely the right figure
    for the wrong year, "4,215 in 2024" where the notes give 4,215 for 2025 (#77). A sentence that gives no year, or
    compares with another period, a line that doesn't itself say the figure's year (its heading's isn't read), and a
    figure too short to say anything, as `unbound` judges one, leave nothing to tell apart."""
    for claim in assay_numbers.quantities(body, NOTES_POLICY):
        if (claim.start in missing or claim.kind not in ("number", "percent")
                or claim.figures < (research.PERCENT_FIGURES if claim.kind == "percent" else 3)):
            continue
        place = Place.at(body, claim.start)
        if not place.years or place.ahead:
            continue
        in_unit, _ = read_in_unit(body, claim, units or {})
        about = [row for row in bank.rows if (assay_numbers.holds(row.figures, claim, NOTES_POLICY)
                                              or in_unit is not None and assay_numbers.holds(row.figures, in_unit, NOTES_POLICY))
                 and not (place.words and (words := row.measures or row.labels) and not set(words) & set(place.words))
                 and not working_input(row, claim, in_unit)]
        # Only the year the line itself gives: a heading's is too loose a reading to warn of every figure under it.
        years = [figure_years(row, claim, in_unit, headed=False) for row in about]
        if not about or not all(years) or any(given & place.years for given in years):
            continue
        given = ", ".join(sorted(set().union(*years)))
        where = about[0].where + (f" and {len(about) - 1} more" if len(about) > 1 else "")
        yield (_line(body, claim.start), WARN, claim.text,
               f"{claim.kind} {claim.form()}: given here for {', '.join(sorted(place.years))}, but the notes give it for "
               f"{given}, at {where}: check the year")


# How far above a table its caption may stand: the line just before it, or one more with a blank between.
CAPTION_REACH = 2


def context_at(text: str, at: int) -> str:
    """The sentence of a text that holds the place given, and for a figure in a table's row, what the row leaves to
    the table: its column's header and the caption just above the table. A row of a table captioned "Larkspur Printing,
    2021 to 2025" reads "| 2022 | 651.5 | -4.5% |" and names no company; the caption and the header "Net margin" say
    what the -4.5% is, as a note's heading and table header say what its row's figures are."""
    sentence = sentence_at(text, at)
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    row = text[start:len(text) if end < 0 else end]
    if not row.lstrip().startswith("|"):
        return sentence
    lines = text[:start].splitlines()
    above = len(lines)
    while above and lines[above - 1].lstrip().startswith("|"):
        above -= 1
    table = lines[above:]
    header = cells(table[0]) if table else []
    column = row[:at - start].count("|") - 1
    named = header[column] if 0 <= column < len(header) and not re.fullmatch(r"[\s\-:|]*", header[column]) else ""
    caption = next((line.strip() for line in reversed(lines[max(0, above - CAPTION_REACH):above]) if line.strip()), "")
    return " ".join(part for part in (sentence, named, caption) if part)


def measured_at(text: str, at: int) -> str:
    """What says what a draft's figure measures: its sentence and, in a table's row, its column's header, but not the
    caption, which names every column's measure at once ("Larkspur: operating margin and staff turnover")."""
    context = context_at(text, at)
    sentence = sentence_at(text, at)
    if context == sentence:
        return sentence
    start = text.rfind("\n", 0, at) + 1
    lines = text[:start].splitlines()
    above = len(lines)
    while above and lines[above - 1].lstrip().startswith("|"):
        above -= 1
    header = cells(lines[above]) if above < len(lines) else []
    row = text[start:at]
    column = row.count("|") - 1
    named = header[column] if 0 <= column < len(header) and not re.fullmatch(r"[\s\-:|]*", header[column]) else ""
    return " ".join(part for part in (sentence, named) if part)


# A year a table's first cell or its caption names.
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
# The scales a bare figure of a working may be in, read as a table or label states them.
SCALES = ("", " million", " billion", " thousand")


def _row_year(text: str) -> int | None:
    """The year a table row is for, when its first cell is one."""
    first = cells(text)[0] if text.lstrip().startswith("|") else ""
    return int(first) if YEAR.fullmatch(first) else None


def year_at(text: str, at: int) -> int | None:
    """The year a figure in a draft's table is for: its row's first cell when that is a year, or else the one year its
    table's caption names ("Cross-sectional: 2025"). None outside a table, or where neither says one year."""
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    row = text[start:len(text) if end < 0 else end]
    if not row.lstrip().startswith("|"):
        return None
    if (year := _row_year(row)) is not None:
        return year
    lines = text[:start].splitlines()
    above = len(lines)
    while above and lines[above - 1].lstrip().startswith("|"):
        above -= 1
    caption = next((line for line in reversed(lines[max(0, above - CAPTION_REACH):above]) if line.strip()), "")
    years = set(YEAR.findall(caption))
    return int(years.pop()) if len(years) == 1 else None


def _bound(body: str, bank: FactBank, claim: assay_numbers.Quantity, sentence: str | None = None
           ) -> tuple[str, list[Row]]:
    """The draft's sentence around a figure, or the wider context given (`context_at`), and the lines of the notes that
    give the figure for what it names: those that share a describing word with it, or two for a figure as short as
    $3.8M or tenfold, which one word in common binds too easily by chance."""
    sentence = sentence_at(body, claim.start) if sentence is None else sentence
    words = research.describing_words(sentence)
    needed = 1 if claim.figures >= 3 else BOUND_WORDS
    return sentence, [row for row in bank.rows if assay_numbers.holds(row.figures, claim, NOTES_POLICY)
                      and len(set(row.labels) & set(words)) >= needed]


def _sign(text: str) -> str:
    """The sign a figure is written with, "+" or "-", or "" for none."""
    return {"+": "+", "-": "-", "−": "-"}.get(text[:1], "")


def _refiled(body: str, claim: assay_numbers.Quantity, sentence: str, bound: list[Row], bank: FactBank) -> str | None:
    """Why a draft's figure copies a rounding of rounded figures, or None. The notes must give it, for what the
    sentence names, as a worked-out figure the facts as filed don't give to the place written (`filed`). Percentages
    as common as 9.3% stand in many workings, so it must be one about the same thing: the sentence names what the
    working's heading or row is about (the company, not only the measure), and writes the figure with the working's
    sign, or none where it has none. A figure in a table whose row or caption names its year (`year_at`) is that year's,
    so a working on a row for another year isn't its source. Other lines may repeat it, an average that takes it in or
    a remark that quotes it, but none may state it from a source it cites itself, since the source then gives the
    figure as written."""
    if claim.kind not in ("number", "percent") or any(row.sourced for row in bound):
        return None
    words = set(research.describing_words(sentence))
    written = _sign(body[claim.start - 1:claim.start]) if claim.start else ""
    year = year_at(body, claim.start)
    for row in bound:
        if not row.subject & words:
            continue
        if year is not None and (other := _row_year(row.text)) is not None and other != year:
            continue
        for found in bank.refiled.get(row.where, []):
            if _sign(found.stated.strip()) != written:
                continue
            # A working in a table of US$ millions writes its figure bare (447.0), and the draft $447.0M: the row is
            # already bound in its unit, so the working's figure is read in the scales a table states too.
            if any(assay_numbers.holds(assay_numbers.evidence(found.stated + scale, policy=NOTES_POLICY), claim, NOTES_POLICY)
                   for scale in SCALES):
                taking = f", taking what {', '.join(found.via)} gives as filed" if found.via else ""
                return (f"the notes work it out at {found.where} from rounded figures, {found.item}; from the SEC's facts "
                        f"as filed{taking}, {found.filed} gives {found.gives}")
    return None


def as_filed_at(body: str, claim: assay_numbers.Quantity, bank: FactBank) -> str | None:
    """`_as_filed` for a draft's figure, read in its sentence and then, where that differs, its wider context (a table
    row with its header and caption)."""
    sentence = sentence_at(body, claim.start)
    found = _as_filed(body, claim, sentence, bank)
    if found is None and (context := context_at(body, claim.start)) != sentence:
        found = _as_filed(body, claim, context, bank, measured_at(body, claim.start))
    return found


def _as_filed(body: str, claim: assay_numbers.Quantity, sentence: str, bank: FactBank, measured: str | None = None
              ) -> str | None:
    """Why a draft's figure the notes don't give is what the facts as filed give, or None. The notes work it out at a
    line from rounded figures (`filed`), and the draft writes what that working comes to from the SEC's facts as filed,
    to the place it writes: a draft corrected as `_refiled` advises, ahead of its notes. It must be that working's
    figure: the sentence names what the line is about and what the working measures (its table column's heading, or
    the line's own words), gives no other year, and writes the working's sign; and the figure is read at no scale but
    the one the line or its table states."""
    if claim.kind not in ("number", "percent") or not bank.refiled:
        return None
    words = set(research.describing_words(sentence))
    measures = set(research.describing_words(measured)) if measured is not None else words
    # A working about one company isn't the copy of a figure the draft gives for another.
    entity = entity_at(body, claim.start, bank.entities) if bank.entities else ""
    written = _sign(body[claim.start - 1:claim.start]) if claim.start else ""
    year = year_at(body, claim.start)
    years = {int(y) for y in YEAR_IN_SENTENCE.findall(sentence)}
    rows = {row.where: row for row in bank.rows}
    for where, found_here in bank.refiled.items():
        row = rows.get(where)
        if row is None or not row.subject & words or (entity and row.entity and row.entity != entity):
            continue
        row_year = _row_year(row.text)
        if row_year is not None and ((year is not None and year != row_year) or (years and row_year not in years)):
            continue
        stated_in = " ".join([row.text, row.heading, *row.header]).lower()
        scales = [scale for scale in SCALES if not scale or scale.strip() in stated_in]
        for found in found_here:
            # Prose seldom writes a "+", so an unsigned figure is the working's positive one.
            if _sign(found.stated.strip()) not in (written, "+" if not written else "") or not measures & _measured_by(row, found.stated):
                continue
            gives = found.gives.lstrip("+")
            if any(assay_numbers.holds(given := assay_numbers.evidence(gives + scale, policy=NOTES_POLICY), claim,
                                       NOTES_POLICY) or assay_numbers.rounds(given, claim) is not None for scale in scales):
                return (f"the SEC's facts as filed give it, not the notes as written: the notes work out {found.stated} "
                        f"at {found.where} from rounded figures, and the same working with the figures as filed, "
                        f"{found.filed}, comes to {found.gives}. Bring the notes' working up to date")
    return None


# A year a sentence names, which a working on a row for another year isn't the figure of.
YEAR_IN_SENTENCE = re.compile(r"\b((?:19|20)\d\d)\b")


def _measured_by(row: Row, stated: str) -> set[str]:
    """What a working's figure on a line measures: its table column's heading and its row's first cell, or for a line
    that isn't a table row, the line's own words."""
    cells = [cell.strip() for cell in row.text.strip().strip("|").split("|")] if row.text.lstrip().startswith("|") else []
    for at, cell in enumerate(cells):
        if stated in cell and at < len(row.header):
            # A column headed only "Result" leaves the measure to the row's first cell ("Net income, 2015 to 2024").
            return set(research.describing_words(row.header[at])) | set(research.describing_words(cells[0] if at else ""))
    return set(row.measures)


def _qualified_by(row: Row, claim: assay_numbers.Quantity, qualifier: re.Pattern[str]) -> str | None:
    """The word that qualifies a figure on a line of the notes, within reach of every place the line gives it, or None
    when one place stands clear of such a word, or the line gives it nowhere this can find."""
    text = " ".join(row.text.split())
    places = [q for q in assay_numbers.quantities(text, NOTES_POLICY)
              if assay_numbers.holds(assay_numbers.evidence(q.text, policy=NOTES_POLICY), claim, NOTES_POLICY)]
    words = []
    for place in places:
        near = qualifier.search(text[max(0, place.start - QUALIFIER_REACH):place.start + len(place.text) + QUALIFIER_REACH])
        if not near:
            return None
        words.append(near.group(0))
    return words[0] if words else None


def _unqualified(claim: assay_numbers.Quantity, sentence: str, bound: list[Row]) -> str | None:
    """Why a draft's figure drops what the notes say it is, or None. Every line of the notes that gives it, for what the
    sentence names, must qualify it the same way, and the sentence not at all: an amount the notes give only as a change
    ("$3.8M of incremental duty cost") stated as a level ("duties cost $3.8M"), or a figure they give only as someone's
    estimate or claim ("a 10x estimated cost saving") stated as a fact, with no word or bracketed source saying whose."""
    money = bool(MONEY.search(claim.text))
    if claim.kind == "number" and claim.figures < 3 and not money or claim.kind not in ("number", "percent", "multiple"):
        return None
    checks = [("change", AS_CHANGE, SAYS_CHANGE)] if claim.kind == "number" and money else []
    checks.append(("estimate", AS_ESTIMATE, SAYS_WHOSE))
    for kind, in_notes, in_draft in checks:
        if in_draft.search(sentence):
            continue
        words = [_qualified_by(row, claim, in_notes) for row in bound]
        if any(word is None for word in words):
            continue
        where = f"{bound[0].where} ({words[0]!r})" + (f" and {len(bound) - 1} more" if len(bound) > 1 else "")
        if kind == "change":
            return (f"the notes give it only as a change, at {where}, and this sentence states it as an amount: say what "
                    "it's a change in, or check the figure")
        return f"the notes give it only as someone's estimate or claim, at {where}, and this sentence states it as fact: say whose it is"
    return None


# Words that give a figure a direction, as a draft's sentence writes them just before it: "rose 3.7%", "save −40% of",
# "a fall of 12.5%". A word reaches the figure across a few words ("grew by almost 12.5%"), never across another figure.
RISE_WORDS = re.compile(r"\b(?:rose|risen|rises?|rising|grew|grown|grows?|growing|growth|increased?|increases|increasing|"
                        r"gain(?:ed|s)?|climb(?:ed|s)?|jump(?:ed|s)?|up|saves?|saved|savings?|higher|improved?|improves)\b",
                        re.I)
FALL_WORDS = re.compile(r"\b(?:fell|fallen|falls?|falling|declined?|declines|declining|decreased?|decreases|decreasing|"
                        r"drop(?:ped|s)?|lost|loses?|down|lower|shrank|shrunk|shrinks?|cut)\b", re.I)
DIRECTION_REACH = 4
# Of those, the words that judge a move as good rather than say which way it went: a net loss or churn that
# "improved", costs "saved", fell. A rounding isn't held to a direction one of them gives (#77).
JUDGED_WORDS = re.compile(r"(?:saves?|saved|savings?|improved?|improves)", re.I)


def _direction_word(sentence: str, at: int) -> tuple[str, str] | None:
    """The word that gives the figure at `at` in a sentence its direction, as ("rise" or "fall", the word), or None: the
    last word of either kind before it, with at most `DIRECTION_REACH` words and no figure between them, and in a table
    in the same cell: "| grow | -0.418 |" names a habit, not a move."""
    before = sentence[:at]
    found = [(match, kind) for kind, words in (("rise", RISE_WORDS), ("fall", FALL_WORDS)) for match in words.finditer(before)]
    if not found:
        return None
    match, kind = max(found, key=lambda pair: pair[0].end())
    between = before[match.end():]
    if re.search(r"[\d|]", between) or len(between.split()) > DIRECTION_REACH:
        return None
    if re.search(r"\b(?:to|from|at)\b", between, re.I):
        return None  # "rose to -2.4%" gives a level, not a move: a negative level may be reached by rising.
    return kind, match.group(0)


def _written_sign(body: str, start: int) -> str:
    """The sign a figure is written with in a text, "+" or "-", or "" for none. A dash after a figure, as in 10-40%,
    makes a range, not a negative."""
    sign = _sign(body[start - 1:start]) if start else ""
    if sign and start >= 2 and (body[start - 2].isalnum() or body[start - 2] in ".%"):
        return ""
    return sign


def _moves_in_notes(row: Row, claim: assay_numbers.Quantity) -> set[str]:
    """Which way a line of the notes says a figure moved, at each place it gives it: "fall" or "rise" by the sign it's
    written with or, with none, by the word before it ("rose 12.5%"), and "" where neither says."""
    text = " ".join(row.text.split())
    moves = set()
    for q in assay_numbers.quantities(text, NOTES_POLICY):
        if not assay_numbers.holds(assay_numbers.evidence(q.text, policy=NOTES_POLICY), claim, NOTES_POLICY):
            continue
        sign = _written_sign(text, q.start)
        word = _direction_word(text, q.start) if not sign else None
        moves.add("fall" if sign == "-" else "rise" if sign == "+" else word[0] if word else "")
    return moves


def _direction(body: str, claim: assay_numbers.Quantity, sentence: str, bank: FactBank) -> str | None:
    """Why the direction a draft gives a figure may be wrong, or None. A figure written negative beside a word of
    increase ("save −40%") says two things at once, and so does one beside a word of decrease ("fell -3.7%"), which reads
    as a double negative. A figure written without a sign beside a word of increase, which every line of the notes
    that gives it for what the sentence names writes negative, states a fall as a rise; and the same the other way."""
    if claim.kind not in ("number", "percent"):
        return None
    offset = body.find(sentence)
    if offset < 0:
        return None
    word = _direction_word(sentence, claim.start - offset)
    if word is None:
        return None
    kind, said = word
    sign = _written_sign(body, claim.start)
    if sign == "-":
        what = "a word of increase" if kind == "rise" else "a word of decrease, so it reads as a double negative"
        return f"direction: written negative beside {said!r}, {what}: say which way it moved"
    if sign:
        return None
    # One describing word in common binds here, even for a figure as short as 3.7%: every line so bound must also
    # write it with the other sign, which chance seldom gives.
    words = set(research.describing_words(sentence))
    bound = [row for row in bank.rows if assay_numbers.holds(row.figures, claim, NOTES_POLICY) and set(row.labels) & words]
    if not bound:
        return None
    opposite = "fall" if kind == "rise" else "rise"
    if all(_moves_in_notes(row, claim) == {opposite} for row in bound):
        where = bound[0].where + (f" and {len(bound) - 1} more" if len(bound) > 1 else "")
        return f"direction: beside {said!r}, but the notes give it as {'a fall' if opposite == 'fall' else 'a rise'}, at {where}"
    return None


def qualifiers(body: str, bank: FactBank) -> Iterator[Found]:
    """Each figure of the draft that the notes hold for what its sentence names, but as something the sentence doesn't
    say: a rounding of rounded figures (`_refiled`), a change, or someone's estimate (`_unqualified`). Warnings: the
    figure may be right, and the sentence may say it in words this doesn't read."""
    for claim in assay_numbers.quantities(body, NOTES_POLICY):
        if claim.figures < 2 and claim.kind in ("number", "percent") and _written_sign(body, claim.start) == "-":
            # A sign and a word that disagree need no precision to be seen: "save −9%".
            if why := _direction(body, claim, sentence_at(body, claim.start), bank):
                yield _line(body, claim.start), WARN, claim.text, f"{claim.kind} {claim.form()}: {why}"
            continue
        if claim.figures < 2 or claim.kind not in ("number", "percent", "multiple"):
            continue
        sentence, bound = _bound(body, bank, claim)
        refiled = _refiled(body, claim, sentence, bound, bank) if bound else None
        # A table row that names nothing ("| 2022 | 651.5 | -4.5% |") is read with its header and caption, but only
        # for this: the sentence alone is read first, so a figure it binds keeps the verdict it had.
        if refiled is None and (context := context_at(body, claim.start)) != sentence:
            _, wider = _bound(body, bank, claim, context)
            refiled = _refiled(body, claim, context, wider, bank) if wider else None
        for why in (refiled, _unqualified(claim, sentence, bound) if bound else None, _direction(body, claim, sentence, bank)
                    if claim.figures >= 2 else None):
            if why:
                yield _line(body, claim.start), WARN, claim.text, f"{claim.kind} {claim.form()}: {why}"


# How many of the notes' lines a warning points to, and how much of each it shows.
NEAREST = 2
EXCERPT = 90
PLAIN_WORD = re.compile(r"[^\W_]{3,}")


def nearest(rows: list[Row], sentence: str, figure: str) -> str:
    """The lines of the notes most like a draft's sentence, by the words of three letters or more they share with it,
    each as where it is and the stretch of it around the figure: the lines a reader should look at first."""
    words = {word.lower() for word in PLAIN_WORD.findall(sentence)}
    ranked = sorted(rows, key=lambda row: -len(words & {word.lower() for word in PLAIN_WORD.findall(row.text)}))[:NEAREST]
    digits = re.search(r"\d[\d,]*(?:\.\d+)?", figure)
    shown = []
    for row in ranked:
        text = " ".join(row.text.split())
        at = text.find(digits.group(0)) if digits else -1
        start = max(0, min(at - EXCERPT // 2, len(text) - EXCERPT)) if at >= 0 else 0
        excerpt = ("..." if start else "") + text[start:start + EXCERPT] + ("..." if start + EXCERPT < len(text) else "")
        shown.append(f"{row.where} {excerpt!r}")
    return "; ".join(shown)


def check_titles(draft: str, bank: FactBank) -> Iterator[Found]:
    """Each title or credential in the draft that no title of the notes gives, read whole. A warning: its words are
    the notes' own, put together into something they don't say."""
    text = assay_text.matchable(draft)
    for found in assay_titles.title_findings(text, bank.titles):
        what = ("a credential the notes don't give word for word" if found.kind == "credential" else
                "a title no title in the notes reads as, so its words may come from two of them")
        yield _line(text, found.start), WARN, found.text, what


def check_links(draft: str, bank: FactBank, given: Rules | None = None) -> Iterator[Found]:
    """Each web address, domain or email in the draft that the notes don't write. The draft is read as written, so a
    domain spelled with a look-alike letter is a domain the notes don't write. The SEC's structured data for a company
    the workspace loads is held too: `claims` holds the notes to it. One `[assay.accept_addresses]` accepts passes,
    with the reason the settings give."""

    def held(url: str) -> bool:
        return address(url) in bank.addresses or sec_data(address(url), bank.companies)

    for line_no, line in enumerate(draft.splitlines(), 1):
        rest = ADDRESS.sub(lambda match: " " * len(match.group(0)) if held(match.group(0)) else match.group(0), line)
        while (found := assay_links.link(rest, bank.links)) is not None:
            place = re.search(rf"(?<![\w.@-]){re.escape(found)}", rest)
            at = place.start() if place else rest.find(found)
            token = next((match for match in TOKEN.finditer(rest) if match.start() <= at < match.end()), None)
            if at < 0 or token is None:
                yield line_no, FAIL, found, "a web address, domain or email the notes don't write"
                break
            written = token.group(0).rstrip(".,;:!?*")
            why = given.accepts(written) if given else None
            if why is not None:
                yield line_no, PASS, written, f"an address the notes don't write, accepted by [assay.accept_addresses]: {why}"
            else:
                yield line_no, FAIL, written, "a web address, domain or email the notes don't write"
            rest = rest[:token.start()] + " " * (token.end() - token.start()) + rest[token.end():]


def places_at(text: str, start: int, end: int) -> set[str]:
    """Which of `PLACES` a stretch of a draft stands in: a caption, a source line, a reference list or a citation."""
    begins = text.rfind("\n", 0, start) + 1
    ends = text.find("\n", end)
    line = text[begins:ends if ends >= 0 else len(text)]
    found = set()
    if CAPTION.match(line):
        found.add("captions")
    if any(match.end() <= start - begins for match in SOURCE_LINE.finditer(line)):
        found.add("sources")
    heading = next((row for row in reversed(text[:begins].split("\n")) if row.lstrip().startswith("#")), "")
    if REFERENCE_HEADING.match(heading.strip()):
        found.add("references")
    if any(match.start() <= start - begins and end - begins <= match.end() for match in CITATION.finditer(line)):
        found.add("citations")
    return found


def check_names(draft: str, given: Rules) -> Iterator[Found]:
    """Each confidential name in the draft, read as a reader sees it, so emphasis or a look-alike letter can't hide it.
    One that stands where `[assay.allowed]` lets that name stand passes, saying where."""
    text = assay_text.matchable(draft)
    for name, pattern in given.name_patterns():
        allowed = given.places_for(name)
        for match in assay_claims.mentions(pattern, text):
            if match.end() <= match.start():
                continue
            where = sorted(places_at(text, match.start(), match.end()) & set(allowed))
            if where:
                yield (_line(text, match.start()), PASS, match.group(0),
                       f"a confidential name, allowed here ({', '.join(where)}) by [assay.allowed]")
            else:
                also = f", and [assay.allowed] lets it stand only in {', '.join(allowed)}" if allowed else ""
                yield _line(text, match.start()), FAIL, match.group(0), f"a confidential name: [assay] forbidden lists {name!r}{also}"


def check_judgments(draft: str, given: Rules) -> Iterator[Found]:
    """Each sentence that makes a judgment the settings list, unless it says whose judgment it is or cites a source."""
    text = assay_text.matchable(draft)
    attributions = [re.compile(pattern, re.I) for pattern in given.attributions]
    at = 0
    for sentence in assay_claims.SENTENCE.split(text):
        at = text.index(sentence, at)
        judged = [match.group(0) for pattern in given.judgments for match in assay_claims.mentions(pattern, sentence)
                  if match.end() > match.start()]
        if judged:
            said = " ".join(sentence.split())[:140]
            if any(pattern.search(sentence) for pattern in attributions):
                yield _line(text, at), PASS, said, "a judgment, attributed"
            elif CITATION.search(sentence):
                yield _line(text, at), PASS, said, "a judgment, with a citation"
            else:
                yield (_line(text, at), FAIL, said, f"a judgment ({', '.join(repr(word) for word in dict.fromkeys(judged))}) "
                       "with no attribution, such as \"in the author's view\", and no citation")
        at += len(sentence)


def check_claims(draft: str, given: Rules) -> Iterator[Found]:
    """Each sentence that makes a claim the settings list as unsupported, and each that names one only to deny it."""
    text = assay_text.matchable(draft)
    disclaimers = list(given.disclaimers)
    at = 0
    for sentence in assay_claims.SENTENCE.split(text):
        at = text.index(sentence, at)
        claimed: list[str] = []
        for pattern in given.unsupported:
            for match in assay_claims.mentions(pattern, sentence):
                if match.end() == match.start():
                    continue
                if assay_claims.disclaimed(*assay_claims.either_side(sentence, match), disclaimers):
                    yield _line(text, at + match.start()), PASS, match.group(0), "named only to deny it"
                elif match.group(0) not in claimed:
                    claimed.append(match.group(0))
        if claimed:
            yield (_line(text, at), FAIL, " ".join(sentence.split())[:140],
                   f"makes a claim [assay] unsupported lists: {', '.join(repr(claim) for claim in claimed)}")
        at += len(sentence)


# A blockquote's attribution at its end: an in-text citation, "(Northbridge Robotics 2026)", or a dash and a few words,
# "— the chief executive": who said it, not what.
CITED_AT_END = re.compile(rf"\s*(?:[-–—]+\s*)?{CITATION.pattern}[.,]?\s*$|\s+(?:[–—]|--)\s*[^–—\n]{{1,80}}$")
# A quotation this short that the notes don't give is more often a term in quotation marks than someone's words.
SHORT_QUOTE = 2


def words_held(parts: list[str], forms: tuple[str, ...]) -> bool:
    """Whether every part of a quotation is in one of the texts, in order, each a run of whole words: "turn in the sec"
    isn't in "return in the second". The first letter may be in either case, as `quotes.located` allows."""
    if not parts:
        return False
    pattern = []
    for number, part in enumerate(parts):
        text = re.escape(part)
        if number == 0 and part[:1].isalpha():
            text = f"[{re.escape(part[0].lower())}{re.escape(part[0].upper())}]" + re.escape(part[1:])
        pattern.append(("(?<!\\w)" if part[:1].isalnum() else "") + text + ("(?!\\w)" if part[-1:].isalnum() else ""))
    compiled = re.compile(".*?".join(pattern), re.S)
    return any(compiled.search(form) for form in forms)


def reference_list(draft: str) -> str:
    """The lines of a draft's reference list, where the titles of the works it cites stand."""
    return "\n".join(line for line, kept in zip(draft.split("\n"), drafts.set_aside(draft).split("\n"), strict=True) if line != kept)


def check_quotations(draft: str, bank: FactBank, given: Rules, references: str = "") -> Iterator[Found]:
    """Each quotation in a draft, read as `check` reads one in a note (`quotes.find_quotes`), held to the notes. One the
    notes quote word for word passes, as does a work's title their Sources lists or the draft's own reference list
    (`references`) give. One the notes give only as their own words, or only the text of a source they cite holds, is a
    warning; one in neither fails, or for a term of a word or two in quotation marks ("the so-called "reset""), warns. A
    quotation attributed to a document `[check.quotations] not_sources` names, a callout ("> [!NOTE]") and an inch mark
    (`without_inch_marks`) are left alone."""
    titles = quotes.source_forms(references) if references else ()
    for quote in quotes.find_quotes("draft", without_inch_marks(draft), (), given.elsewhere()):
        if quote.status == "not_a_source" or quote.form == "blockquote" and quote.text.startswith("[!"):
            continue
        text = CITED_AT_END.sub("", quote.text) if quote.form == "blockquote" else quote.text
        parts = quotes.pieces(text)
        if not parts or words_held(parts, bank.quoted):
            continue
        if len(parts) == 1 and (words_held(parts, bank.listed) or words_held(parts, titles)):
            continue
        if words_held(parts, bank.quotable):
            yield quote.line_no, WARN, text, "the notes give these words as their own, not as a quotation of anyone"
            continue
        held = next((url for url in bank.sources if words_held(parts, bank.source_forms(url))), None)
        if held is not None:
            yield quote.line_no, WARN, text, f"supported by a source, not by the notes ({held})"
            continue
        texts = {"the notes": bank.quotable, **{url: bank.source_forms(url) for url in bank.sources}}
        capitals = quotes.case_only(parts, [form for forms in texts.values() for form in forms])
        where = "nor in the text of a source they cite" if bank.sources else "and no source they cite has been fetched"
        why = f"not in the notes, {where}: {closest_run(parts, texts)}" + (quotes.CAPITALS if capitals else "")
        if len(" ".join(parts).split()) <= SHORT_QUOTE:
            yield (quote.line_no, WARN, text, "a term in quotation marks, or a short quotation the notes don't give; "
                   "if it quotes someone, the notes should give it word for word: " + why)
        else:
            yield quote.line_no, FAIL, text, why


def closest_run(parts: list[str], texts: dict[str, tuple[str, ...]]) -> str:
    """How much of a quotation the notes or a source holds, as `quotes.closest` says it of a note's, with the first
    letter in either case, as a quotation may change it."""
    if any(quotes.appears_in(parts, form) for forms in texts.values() for form in forms):
        return "its words are there only inside other words"
    said = [quotes.closest(parts, texts)]
    if parts[0][:1].isalpha():
        said.append(quotes.closest([parts[0][0].swapcase() + parts[0][1:], *parts[1:]], texts))
    best = max(said, key=lambda found: int(match.group(1)) if (match := re.match(r"the first (\d+)", found)) else 0)
    if best.startswith("no run"):
        return "no run of its opening words is in the notes" + (" or a source they cite" if len(texts) > 1 else "")
    return best


PASSED = {
    "numbers": "every figure is in the notes",
    "quotations": "every quotation is in the notes",
    "titles": "every title is one the notes give",
    "links": "every address is one the notes write",
    "names": "no confidential name",
    "claims": "no unsupported claim",
    "judgments": "every judgment attributed or cited",
    "plans": "no plan dated to a period begun by the cut-off",
}


# ---------------------------------------------------------------- judging and sealing

def seal_parts(path: Path, bank: FactBank, given: Rules) -> dict[str, str]:
    """What a verdict on a draft is tied to: its exact bytes, the notes, the sources' text, the rules, and the version
    of the assay that judged it."""
    code = {f"{p.parent.name}/{p.name}": assay_seal.file_digest(p) for p in CODE}
    return {str(key): str(value) for key, value in assay_seal.with_checker({
        "draft": assay_seal.digest(path.read_bytes()),
        "notes": bank.notes_digest,
        "sources": bank.sources_digest,
        "rules": assay_seal.value_digest({"settings": given.digestible(), "sections": list(EVIDENCE_SECTIONS), "code": code,
                                          "companies": sorted(bank.companies), "entities": list(bank.entities),
                                          "filed": sorted(f"{r.where} {r.item} {r.gives}" for found in bank.refiled.values()
                                                          for r in found)}),
    }).items()}


def judge_one(path: Path, bank: FactBank, given: Rules) -> tuple[list[Result], dict[str, str]]:
    """Every result for one draft, its verdict last, and the parts of its seal."""
    draft = drafts.read_draft(path)
    # What the draft says, without its reference list or the sections that are records; the reference list is kept
    # for its addresses, and the whole draft for confidential names, which may stand nowhere they aren't allowed.
    said = drafts.set_aside(draft, given.records)
    found: dict[str, list[Found]] = {
        "numbers": list(check_numbers(said, bank)),
        "quotations": list(check_quotations(said, bank, given, reference_list(draft))),
        "titles": list(check_titles(said, bank)),
        "links": list(check_links(drafts.set_aside(draft, given.records, references=False), bank, given)),
    }
    if given.forbidden:
        found["names"] = list(check_names(draft, given))
    if given.unsupported:
        found["claims"] = list(check_claims(said, given))
    if given.judgments:
        found["judgments"] = list(check_judgments(said, given))
    if given.cutoff:
        found["plans"] = [(line, WARN, written, why) for line, written, why in plans.check(said, date.fromisoformat(given.cutoff))]
    results: list[Result] = []
    for check, items in found.items():
        results += [Result(path.name, line, check, verdict, item, detail) for line, verdict, item, detail in items]
        if not any(verdict != PASS for _, verdict, _, _ in items):
            results.append(Result(path.name, 0, check, PASS, "", PASSED[check]))
    failures = sum(r.verdict == FAIL for r in results)
    warnings = sum(r.verdict == WARN for r in results)
    parts = seal_parts(path, bank, given)
    verdict = FAIL if failures else WARN if warnings else PASS
    results.append(Result(path.name, 0, VERDICT, verdict, assay_seal.value_digest(parts),
                          f"{failures} failed, {warnings} warned, on {', '.join(found)}"))
    return results, parts


def _chosen(ws: Workspace, drafts: list[Path] | None) -> list[Path]:
    if not drafts:
        return draft_files(ws)
    missing = [str(path) for path in drafts if not path.is_file()]
    if missing:
        raise ValueError(f"No such draft: {', '.join(missing)}")
    return list(drafts)


def judge(ws: Workspace, con: sqlite3.Connection, drafts: list[Path] | None = None) -> list[Result]:
    """Judge each draft named, or with None or none named, every Markdown file in the drafts folder. Returns every
    result, each draft's verdict row last among its own. Records each verdict and its seal in `assay_verdicts`, and
    writes data/assay.csv. Raises ValueError for unusable settings or a draft that doesn't exist."""
    given = rules(ws)
    paths = _chosen(ws, drafts)
    given.check_scopes(ws, [*draft_files(ws), *paths])
    con.executescript(SCHEMA)
    banks: dict[tuple[str, ...] | None, FactBank] = {}
    results: list[Result] = []
    for path in paths:
        found, parts = judge_one(path, bank_for(ws, con, path, given, banks), given)
        results += found
        verdict = found[-1]
        con.execute("INSERT OR REPLACE INTO assay_verdicts(draft, seal, verdict, failures, warnings, parts, judged_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (path.name, verdict.item, verdict.verdict, sum(r.verdict == FAIL and r.check != VERDICT for r in found),
                     sum(r.verdict == WARN and r.check != VERDICT for r in found), json.dumps(parts, sort_keys=True), now()))
    con.commit()
    ws.data.mkdir(parents=True, exist_ok=True)
    with (ws.data / REPORT).open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["draft", "line_no", "check", "verdict", "item", "detail"])
        writer.writerows((r.draft, r.line, r.check, r.verdict, r.item, r.detail) for r in results)
    return results


def bank_for(ws: Workspace, con: sqlite3.Connection, path: Path, given: Rules,
             banks: dict[tuple[str, ...] | None, FactBank] | None = None) -> FactBank:
    """The notes a draft is held to (`Rules.notes_for`), read as its evidence; read once for each set of notes."""
    notes = given.notes_for(ws, path)
    key = tuple(note.name for note in notes) if notes is not None else None
    banks = {} if banks is None else banks
    if key not in banks:
        banks[key] = fact_bank(ws, con, notes)
    return banks[key]


def stale(ws: Workspace, con: sqlite3.Connection, path: Path) -> list[str] | None:
    """What has changed since a draft was last judged: any of "draft", "notes", "sources" and "rules". None when it
    was never judged. An empty list means its last verdict still vouches for it."""
    con.executescript(SCHEMA)
    row = con.execute("SELECT parts FROM assay_verdicts WHERE draft=? ORDER BY judged_at DESC, rowid DESC LIMIT 1",
                      (path.name,)).fetchone()
    if row is None:
        return None
    given = rules(ws)
    changed: list[str] = assay_seal.changed(json.loads(row[0]), seal_parts(path, bank_for(ws, con, path, given), given))
    return changed


def resolve(ws: Workspace, given: str) -> Path:
    """A draft named on the command line: as a path, or failing that, a file in the drafts folder."""
    path = Path(given).expanduser()
    if path.is_file():
        return path.resolve()
    if (drafts_folder(ws) / path).is_file():
        return drafts_folder(ws) / path
    raise ValueError(f"No such draft: {given}. Name a file, or one in {drafts_folder(ws)}.")


def run(ws: Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Print each failure and warning and each draft's verdict with a short seal. Exits 1 when a draft fails."""
    try:
        named = [resolve(ws, str(given)) for given in getattr(args, "drafts", None) or []]
        results = judge(ws, con, named or None)
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 1
    if not results:
        print(f"No drafts to judge: {drafts_folder(ws)} has no Markdown, Word, PDF or HTML files.", file=sys.stderr)
        return 0
    # Each draft's findings are compared with the last time that draft was judged, so judging one draft alone doesn't
    # count another's findings as fixed.
    findings: list[history.Finding] = []
    # A pass with a reason, such as a figure that rounds the notes' or a name allowed where it stands, is listed with
    # --all and counted otherwise, so what was let through is never silent.
    passed: list[str] = []
    for r in results:
        if r.check != VERDICT:
            if r.verdict != PASS:
                findings.append(history.Finding(history.fingerprint(r.check, r.verdict, r.item, r.detail),
                                                f"  {r.verdict.upper()} {r.check} {r.draft}:{r.line} {r.item[:90]!r}: {r.detail}",
                                                "failure" if r.verdict == FAIL else "warning"))
            elif r.line:
                passed.append(f"  PASS {r.check} {r.draft}:{r.line} {r.item[:90]!r}: {r.detail}")
            continue
        changes = history.compare(con, f"assay {r.draft}", findings)
        history.report(changes, findings, bool(getattr(args, "all", False)))
        if getattr(args, "all", False) and passed:
            print(f"Passed with a reason ({len(passed)}):")
            for line in passed:
                print(line)
        print(f"{r.draft}: {r.verdict.upper()} ({r.detail}), seal {r.item[:12]}")
        if passed:
            print(f"  {len(passed)} passed with a reason given (a rounding, a denial, a name where it's allowed)"
                  + ("" if getattr(args, "all", False) else "; --all lists them"))
        if not changes.first:
            print(f"  {changes.summary()}")
        findings, passed = [], []
    print(f"wrote {ws.data / REPORT}")
    return 1 if any(r.check == VERDICT and r.verdict == FAIL for r in results) else 0
