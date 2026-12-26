"""The research checks: what the notes say, held against the sources they cite.

- `citations`: every source key a line cites has an address, from its note's Sources list, the note it borrows from,
  or another note's list it names outright; and every entry in a list has an address that something cites.
- `quotations`: words in quotation marks appear exactly in the text of a source the line cites.
- `arithmetic`: a worked-out figure recomputes from its working, written in brackets after it or as a sum such as
  `150.4 + 43.2 = $193.6 million`. A worked-out row whose arithmetic can't be read is reported as such, never guessed at.
- `numbers`: the assay's number check, with its `MEASURED` policy, judges each row against the text of the sources it
  cites, never against the pool of everything fetched. Three things are read for it first. A figure a Chinese page
  counts in 万 or 亿 is written out in full (`cjk`), in the note and in the source alike. A table that states its unit
  once, in its first heading or the line leading into it, has each bare cell judged in that unit as well. And a
  source's line ends are read as one character each, so a figure a PDF wrapped is still one figure. Two things are
  read after. A figure the source holds only away from every word the row describes it by is a warning, since it may
  be the source's figure for something else. And on a worked-out row, each input of its working must be traced to a
  row of the notes this check judged, another working, or a source the row cites: the arithmetic can be right and its
  inputs made up.

A key cited with a pinpoint, as `S1 p.47` or `S1 §Note 12`, holds a quotation or a figure to that page or section of
its source (`pages`). One the source holds elsewhere fails as not on the page, or not in the section, cited.

The first three are the standalone commands `drillcore citations`, `quotes` and `arithmetic`, whose modules do the
work; this one turns what they find into results, so `check` reports what they report. The fourth is here alone.

A fifth, `sections`, runs only for a workspace whose settings name sections of the notes (`sections`). It reads what
the quotations and numbers checks judged, and says whether each named section has enough lines held to a source.

Each check gives a `Result` for each thing it looked at. A result passes, fails, wasn't judged, or is a warning, and
says why: a source whose text was never fetched, or a row that names no source, is neither a pass nor a failure, and
neither is a Sources entry nothing cites, though that's worth a look. A failure or a warning that a row of
checks/waivers.csv accepts is waived instead, with the waiver's reason; a waiver that has lapsed or matches nothing is
a warning of the check "waivers" (see `waivers`).

The assay is the deterministic fact checker in tools/assay, kept in this repository and mirrored into Pyrite. The
number check here is its `MEASURED` policy, and `quotes` reads text the way it does.
"""
import csv
import re
import sqlite3
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

from assay import numbers as assay_numbers
from assay import text as assay_text
from assay.findings import Finding

from . import arithmetic as arithmetic_check
from . import citations as citation_check
from . import cjk, formula, measures, pages, sections, sourcedb, waivers
from . import quotes as quote_check
from .measures import MONEY, unit_stated
from .sourcedb import CJK, URL, NoteLine, doc_numbers, find_number, keys_by_note, note_files, note_lines, record_sources, table_headers, without_keys
from .workspace import Workspace

# The policy for evidence nobody wrote as a list of facts: a filing states its unit once in a table's heading and rounds
# as it pleases. Nothing is worked out under it, as under the default.
POLICY = assay_numbers.MEASURED
CHECKS = ("citations", "quotations", "arithmetic", "numbers")
PASS, FAIL, NOT_JUDGED, WARN = "pass", "FAIL", "not judged", "warning"
# A failure or a warning a person has accepted, by a row of checks/waivers.csv (see `waivers`).
WAIVED = "waived"
VERDICT = {
    # waivers: one that lapsed because what it was judged against changed, and one that matched nothing
    "lapsed_waiver": WARN, "unused_waiver": WARN,
    # citations: a key cited, then an entry in a Sources list and the fetching of its address
    "resolves": PASS, "unresolved": FAIL, "no_url": FAIL, "no_lender": FAIL, "unused": WARN,
    # citations: a key written in brackets, as "(S2)", where no note has a Sources list: once a note for each key
    "unlisted_key": WARN,
    # citations: a line marked as the notes' own measurements that cites a source of its own, and so is judged
    "marked_but_cited": WARN,
    # citations: a Sources entry whose title its stored source doesn't hold
    "entry_mismatch": WARN,
    "not_fetched": NOT_JUDGED, "fetch_failed": NOT_JUDGED, "fetch_refused": NOT_JUDGED, "no_text": NOT_JUDGED,
    # citations: a cited address with nothing at it, on two fetches an hour or more apart
    "source_gone": FAIL,
    # quotations
    "exact": PASS, "not_in_source": FAIL, "quotes_a_non_source": NOT_JUDGED, "not_near_speaker": WARN,
    # quotations and numbers cited at a page or section
    "not_on_cited_page": FAIL, "not_in_cited_section": FAIL,
    # arithmetic, and a working on a row the notes don't mark as worked out, which isn't recomputed
    "recomputes": PASS, "does_not_recompute": FAIL, "not_parsed": NOT_JUDGED, "not_recomputed": NOT_JUDGED,
    # numbers: a figure the source holds, and one it holds only away from every word the row describes it by
    "supported": PASS, "not_near_label": WARN,
    # numbers: a share in words ("half of") a source doesn't give in those words, which it may give as a figure
    "share_in_words": WARN,
    # numbers: a figure the source holds, but at a scale it contradicts, or only for another full year
    "wrong_scale": FAIL, "other_period": FAIL,
    # numbers, on a worked-out row: the figures its working starts from, traced to the notes or a source
    "inputs_traced": PASS, "input_not_traced": WARN, "input_not_judged": NOT_JUDGED,
    # any check that needs a source
    "source_text_unavailable": NOT_JUDGED, "no_source_key": NOT_JUDGED,
    # numbers: a row the notes give as their own measurements, which isn't held to what it links
    "own_measure": NOT_JUDGED,
    # sections a workspace names: enough lines under the heading held to a source, too few, none matching, or too few
    # until a source is fetched; and a rule that covers no note
    "covered": PASS, "thin": FAIL, "section_missing": FAIL, "section_not_judged": NOT_JUDGED, "unused_rule": WARN,
}
REPORT = "research_checks.csv"
# The checks that judge a line against the text of a source. When none of their results was judged, a run has shown
# nothing about the notes, however few failures it counts.
AGAINST_SOURCES = ("quotations", "numbers")
# A row the notes give as their own measurements (`sourcedb.OWN_MEASURE`): what it links names what was measured, and
# its figures aren't looked for there.
OWN_MEASURE = "own_measure"
OWN_SAID = ("the notes give its figures as their own measurements (MEASURED or OWN on the row, its heading or its "
            "lead-in), so they aren't judged against a source")
# Statuses that aren't judged by the workspace's own say-so, so even a strict run leaves them be: a quotation of what
# it says isn't a source, and a working on a row the notes don't say was worked out, which is a notice only.
DECLARED = frozenset({"quotes_a_non_source", "not_recomputed", OWN_MEASURE})
# Where a line ends in a source, with the blanks around it. A PDF's text wraps a sentence wherever its page did, and on
# Windows ends each line with two characters, so "$31" at the end of one line and "million" at the start of the next
# were read as 31 and a stray word. Read as one line end, they're the one figure the sentence wrote.
LINE_END = re.compile(r"[ \t]*\r?\n[ \t]*")


@dataclass(frozen=True)
class Result:
    check: str
    note: str
    line_no: int
    status: str
    keys: tuple[str, ...]
    # What was judged: the key, the quotation, the arithmetic or the number, as the note writes it.
    item: str
    detail: str
    row_text: str
    # The waiver that accepts this finding, as the report gives it: why, who and when. "" when none does.
    waiver: str = ""
    # For arithmetic, what was worked: a row's own working or a table's total (`arithmetic.Result.kind`).
    part: str = ""

    @property
    def verdict(self) -> str:
        return WAIVED if self.waiver else VERDICT[self.status]

    @property
    def kind(self) -> str:
        """What one result counts, as a report would name it: a quotation, a source entry, a working or a table's
        total, a row of figures, one figure of a row, or an input of a worked-out row."""
        if self.check == "quotations":
            return "quotation"
        if self.check == "citations":
            return "entry"
        if self.check == "arithmetic":
            return self.part or arithmetic_check.WORKING
        if self.check == "numbers":
            if self.status.startswith("input"):
                return "input"
            return "figure" if self.status in ("not_near_label", "wrong_scale", "other_period") else "row"
        return self.check


class Sources:
    """The text behind each source key, read from the database once."""

    def __init__(self, ws: Workspace, con: sqlite3.Connection) -> None:
        self.con = con
        names = [path.name for path in note_files(ws)]
        self.borrows: dict[str, str] = ws.config().get("notes", {}).get("borrows", {})
        self.urls = keys_by_note(con, names, self.borrows)
        # A bot check an older version stored as a page's text is no text of the page's (`sourcedb.stale_bot_checks`).
        self.bot_checks = sourcedb.stale_bot_checks(con)
        self._text: dict[str, str | None] = {}
        self._readable: dict[str, str] = {}
        self._numbers: dict[str, list[float]] = {}
        self._evidence: dict[tuple[str, pages.Pin | None], assay_numbers.Evidence] = {}
        self._joined: dict[tuple[tuple[str, pages.Pin | None], ...], assay_numbers.Evidence] = {}
        self._regions: dict[tuple[str, pages.Pin], tuple[pages.Region | None, str]] = {}
        self._places: dict[str, dict[str, tuple[list[Decimal], list[int]]]] = {}
        self._at: dict[str, dict[int, assay_numbers.Quantity]] = {}

    def text(self, url: str) -> str | None:
        if url not in self._text:
            row = self.con.execute("SELECT text FROM documents WHERE url=?", (url,)).fetchone()
            self._text[url] = row[0] if row and row[0] and url not in self.bot_checks else None
        return self._text[url]

    def unavailable_said(self, note: str, keys: tuple[str, ...]) -> str:
        """Why no text is held for the sources cited, when a source's stored text reads as a bot check."""
        stale = [url for url in dict.fromkeys(url for key in keys for url in self.urls[note].get(key, []))
                 if url in self.bot_checks]
        return sourcedb.stale_said(stale) if stale else "no text was fetched for the sources it cites"

    def readable(self, note: str, keys: tuple[str, ...]) -> list[str]:
        """The addresses behind the keys whose text was fetched, in the order the keys are cited."""
        urls = dict.fromkeys(url for key in keys for url in self.urls[note].get(key, []))
        return [url for url in urls if self.text(url) is not None]

    def textless(self, note: str, keys: tuple[str, ...]) -> list[str]:
        """The keys cited that give an address but have no text behind any of theirs, so nothing was judged by them."""
        return [key for key in dict.fromkeys(keys)
                if self.urls[note].get(key) and all(self.text(url) is None for url in self.urls[note][key])]

    def numbers(self, url: str) -> list[float]:
        """Every number a source's text holds, in order of size, as `figures` reads them."""
        if url not in self._numbers:
            self._numbers[url] = doc_numbers(self.text(url) or "")
        return self._numbers[url]

    def chinese(self, url: str) -> bool:
        return len(CJK.findall((self.text(url) or "")[:20000])) > 50

    def matchable(self, url: str) -> str:
        """A source's text as the assay reads it, with figures counted in 万 or 亿 written out in full. Reading a long
        filing this way takes a moment, so it's done once."""
        if url not in self._readable:
            self._readable[url] = as_assay_reads(self.text(url) or "")
        return self._readable[url]

    def region(self, url: str, pin: pages.Pin) -> tuple[pages.Region | None, str]:
        """The stretches of a source's text a pinpoint names, or None and why they can't be read."""
        if (url, pin) not in self._regions:
            self._regions[url, pin] = pages.region(self.con, url, self.text(url) or "", pin)
        return self._regions[url, pin]

    def evidence(self, urls: list[str], pinned: dict[str, pages.Pin] | None = None) -> assay_numbers.Evidence:
        """What the sources state between them, each read only at the page or section `pinned` holds it to. Each is
        read on its own, so a number at the end of one and a scale word at the start of the next aren't read as one
        figure."""
        key = tuple((url, (pinned or {}).get(url)) for url in urls)
        if key not in self._joined:
            for url, pin in key:
                if (url, pin) not in self._evidence:
                    stretches = self.region(url, pin)[0] if pin else None
                    if stretches is None:
                        # The whole source: read once, for what it holds and where each figure stands.
                        self._read(url)
                        self._evidence[url, pin] = self._evidence[url, None]
                    else:
                        text = as_assay_reads(pages.region_text(self.text(url) or "", stretches))
                        self._evidence[url, pin] = assay_numbers.evidence(text, policy=POLICY)
            self._joined[key] = combined([self._evidence[part] for part in key])
        return self._joined[key]

    def _read(self, url: str) -> None:
        """Read every quantity a source states, once: what it holds, as the assay's `evidence` gives it under the
        measured policy, and where each figure stands. Reading a long filing takes seconds, so both come from one read."""
        if url in self._places:
            return
        found = assay_numbers.quantities(self.matchable(url), POLICY)
        self._evidence[url, None] = evidence_of(found)
        # Each figure is indexed by the kinds `assay_numbers.readings` looks for: a figure in cents in whole units,
        # apart from the other numbers, and a bare number among the bare ones as well.
        index: dict[str, list[tuple[Decimal, int]]] = {kind: [] for kind in assay_numbers.WRITTEN}
        for quantity in found:
            if (whole := quantity.whole()) is not None:  # 30 cents stands where a claim's $0.30 is looked for.
                index["cents"].append((whole[1], quantity.start))
            elif quantity.kind in index and quantity.amount is not None:
                index[quantity.kind].append((quantity.amount, quantity.start))
                if quantity.plain():
                    index["bare"].append((quantity.amount, quantity.start))
        self._places[url] = {}
        self._at[url] = {quantity.start: quantity for quantity in found}
        for kind, held in index.items():
            held.sort()
            self._places[url][kind] = ([amount for amount, _ in held], [start for _, start in held])

    def places(self, url: str, claim: assay_numbers.Quantity) -> list[int]:
        """Where in a source's readable text the figure a claim states stands, as the assay would find it: the same
        value to the claim's precision, at any scale the measured policy allows a figure of its length, each way
        `assay_numbers.readings` reads it. A percentage is found as a percentage, or as a bare number, as the policy
        reads one. A figure in cents is found in whole units and as a bare number, at that scale only: 62 cents where
        the source gives $0.62, and never where it gives $62."""
        if url not in self._places:
            self._read(url)
        starts: list[int] = []
        for kind, amount, exponent, shifts in assay_numbers.readings(claim, POLICY):
            amounts, at = self._places[url][kind]
            slack = Decimal(5).scaleb(exponent - 1)
            for shift in shifts:
                low, high = (amount - slack).scaleb(-shift), (amount + slack).scaleb(-shift)
                i = bisect_left(amounts, low)
                while i < len(amounts) and amounts[i] <= high:
                    starts.append(at[i])
                    i += 1
        return list(dict.fromkeys(starts))

    def quantity_at(self, url: str, start: int) -> assay_numbers.Quantity:
        """The quantity a source's readable text states at a place `places` gave."""
        if url not in self._at:
            self._read(url)
        return self._at[url][start]

def evidence_of(found: list[assay_numbers.Quantity]) -> assay_numbers.Evidence:
    """What `assay_numbers.evidence(text, policy=POLICY)` gives, from the quantities it would read in that text. The
    tests hold the two equal, so a change in the assay shows there."""
    return assay_numbers.evidence_in(found)


def as_assay_reads(text: str) -> str:
    """A source's text as the assay reads it, with its line ends evened out and figures counted in 万 or 亿 written out."""
    return cjk.in_digits(assay_text.matchable(LINE_END.sub("\n", text)))


def combined(parts: list[assay_numbers.Evidence]) -> assay_numbers.Evidence:
    """Several sources' evidence as one."""
    if len(parts) == 1:
        return parts[0]

    def written(name: str) -> frozenset[str]:
        return frozenset().union(*(getattr(part, name) for part in parts))

    def amounts(name: str) -> tuple[Decimal, ...]:
        return tuple(sorted(set().union(*(getattr(part, name) for part in parts))))

    return assay_numbers.Evidence(written("numbers"), written("percents"), written("spelled"), written("multiples"),
                                  amounts("number_amounts"), amounts("percent_amounts"), written("spaced"),
                                  written("cents"), amounts("cents_amounts"), written("bare"), amounts("bare_amounts"))


def body_of(line: NoteLine, known: dict[str, list[str]]) -> str:
    """A line as the checks read it: its web addresses gone, and its source keys blanked so "S11" isn't a number."""
    return without_keys(URL.sub(" ", line.text), known)


# ---------------------------------------------------------------- the standalone checks, as results

def citations(ws: Workspace, lines: list[NoteLine], sources: Sources) -> Iterator[Result]:
    """`drillcore citations`, as results: each key a line cites, then each problem with a Sources entry. A source not
    yet fetched, or whose fetch failed or gave no text, is an error there and not judged here: a citation stands on its
    key having an address."""
    texts = {(line.note, line.line_no): line.text for line in lines}
    found, findings = citation_check.examine(ws, sources.con)
    for cited in found:
        yield Result("citations", cited.note, cited.line, "resolves" if cited.status == "resolves" else "unresolved",
                     (cited.key,), cited.key, cited.detail, cited.text)
    for finding in findings:
        if finding.kind == "no_entry":
            continue  # Each is a citation above.
        yield Result("citations", finding.note, finding.line, finding.kind, (finding.key,) if finding.key else (), finding.key,
                     finding.message, texts.get((finding.note, finding.line), ""))


QUOTE_STATUS = {"exact": "exact", "not_near_speaker": "not_near_speaker", "not_found": "not_in_source", "no_text": "source_text_unavailable",
                "no_source": "no_source_key", "not_a_source": "quotes_a_non_source",
                "not_on_cited_page": "not_on_cited_page", "not_in_cited_section": "not_in_cited_section"}


def quotations(ws: Workspace, lines: list[NoteLine], sources: Sources) -> Iterator[Result]:
    """`drillcore quotes`, as results: each quotation, and the source that holds it or why none was found to."""
    texts = {(line.note, line.line_no): line.text for line in lines}
    for quote in quote_check.examine(ws, sources.con):
        yield Result("quotations", quote.note_file, quote.line_no, QUOTE_STATUS[quote.status], quote.keys, quote.text,
                     (quote.matched_url or "") if quote.status == "exact" else quote.detail,
                     texts.get((quote.note_file, quote.line_no), ""))


ARITHMETIC_STATUS = {"ok": "recomputes", "wrong": "does_not_recompute", "unparsed": "not_parsed", "unmarked": "not_recomputed"}


def arithmetic(workings: list[arithmetic_check.Result], lines: list[NoteLine]) -> Iterator[Result]:
    """`drillcore arithmetic`, as results: each working, and how it came out."""
    keys = {(line.note, line.line_no): line.keys for line in lines}
    for worked in workings:
        yield Result("arithmetic", worked.note, worked.line, ARITHMETIC_STATUS[worked.status], keys.get((worked.note, worked.line), ()),
                     worked.item, worked.why or worked.detail, worked.text, part=worked.kind)


# ---------------------------------------------------------------- numbers, by the assay

# What research notes write in digits that measures nothing (dates, years, period labels such as 9M 2025, identifiers
# and unit labels) is set aside by the measured policy itself, and an accounting negative, $(103,567) thousand, is
# read as that number. Before the assay's version 1.1 Drillcore did both here.


# A table often states its unit once: "US$M" as its first heading, "US$ millions except per share" as the line
# leading into it, or "(US$ millions; S1)" in the heading of the section it's in. A bare cell there, 6.2, claims $6.2
# million, and a release that says "$6.2 million" in a sentence supports it. So a cell the assay doesn't find as
# written is judged again in the table's unit, and passes on either reading: a per-share figure or a count in the same
# table is still found as written. Nothing else about the check moves, and a short figure still isn't matched across
# scales.
BARE = re.compile(r"\(?\d[\d,]*(?:\.\d+)?\)?")


@dataclass(frozen=True)
class Stated:
    """The units a table states for the figures in one of its rows: once for the whole table, in its first heading cell
    or the line leading into it, and for each column, in that column's heading, as "Cost ($M)" does. Then whether its
    first heading cell, and each column's heading, names a currency, as "Line (EUR)" does (`CURRENCY_NAMED`)."""
    table: str = ""
    columns: tuple[str, ...] = ()
    money: bool = False
    money_columns: tuple[bool, ...] = ()


# A currency named in a table's first heading cell, a column's heading or a row's label, as "Line (EUR)" or "Price
# (US$)" name one: the figures there are amounts of it, so a lowercase m or bn written against one is its scale, as it
# is after a currency sign ("EUR 46.3m"). Anywhere else 46.3m may be metres or minutes, and is read bare as before. A
# line leading into a table names a currency in passing too often to count.
CURRENCY_NAMED = re.compile(rf"{MONEY}(?![A-Za-z])")
CASH_SCALE = re.compile(r"(?P<letter>m|mn|bn)(?![A-Za-z\d²³])")
CASH_WORD = {"m": "million", "mn": "million", "bn": "billion"}


def currency_named(text: str) -> bool:
    return bool(CURRENCY_NAMED.search(text))


HEADING_MARKS = re.compile(r"^(#{1,6})\s")


def stated_units(text: str) -> dict[int, Stated]:
    """For each row of a note's or draft's tables, below its heading row, the units its table states, by line number:
    in its first heading cell, else the line leading into it, else the nearest heading above it that states one, as
    "### Inputs (US$ millions unless stated)" does for every table under it until the next heading of its level. A row
    whose table states no unit and names no currency isn't given."""
    units: dict[int, Stated] = {}
    lead_in = ""
    stated: Stated | None = None
    headings: list[tuple[int, str]] = []  # The headings above, as (level, the unit each states).
    for line_no, line in enumerate(text.splitlines(), 1):
        row = line.strip()
        if row.startswith("|"):
            if stated is None:
                heads = [cell.strip() for cell in row.strip("|").split("|")]
                above = next((unit for _, unit in reversed(headings) if unit), "")
                stated = Stated(unit_stated(heads[0]) or unit_stated(lead_in) or above, tuple(unit_stated(cell) for cell in heads),
                                currency_named(heads[0]), tuple(currency_named(cell) for cell in heads))
            elif stated.table or any(stated.columns) or stated.money or any(stated.money_columns):
                units[line_no] = stated
            continue
        if stated is not None or row.startswith("#"):
            stated, lead_in = None, ""
        if marks := HEADING_MARKS.match(row):
            level = len(marks.group(1))
            headings = [(above, unit) for above, unit in headings if above < level] + [(level, unit_stated(row))]
        elif row and not row.startswith("#"):
            lead_in = row
    return units


def table_units(ws: Workspace) -> dict[tuple[str, int], str]:
    """For each row of a table that states its unit once, that unit, by (note, line number). The unit is read from the
    table's first heading cell, or failing that from the line of prose that leads into the table, or from a heading
    above it (`stated_units`)."""
    return {(path.name, line_no): stated.table for path in note_files(ws)
            for line_no, stated in stated_units(path.read_text(encoding="utf-8")).items() if stated.table}


# A line that opens with a label ending in a colon, as "COMPUTED, US$ millions: 377.2 to 418.6" does. A unit the label
# states is the unit of the bare figures after it.
LABELLED = re.compile(r"^[-*+]?\s*(?P<label>[^:|\n]{1,80}):")


def unit_spans(text: str, stated: Stated | None) -> list[tuple[int, int, str]]:
    """The stretches of one line of a note or draft whose bare figures are in a unit stated elsewhere, as (start, end,
    unit): each cell of a table row past its label, in the unit its row's label states, else its column's heading,
    else its table; or the rest of a line after a label that states a unit."""
    if not text.lstrip().startswith("|"):
        labelled = LABELLED.match(text)
        unit = unit_stated(labelled.group("label")) if labelled else ""
        return [(labelled.end(), len(text), unit)] if labelled and unit else []
    bars = [at for at, char in enumerate(text) if char == "|"]
    spans = []
    label = text[bars[0] + 1:bars[1]] if len(bars) > 1 else ""
    for index in range(1, len(bars) - 1):
        column = stated.columns[index] if stated and index < len(stated.columns) else ""
        unit = unit_stated(label) or column or (stated.table if stated else "")
        if unit:
            spans.append((bars[index] + 1, bars[index + 1], unit))
    return spans


def unit_at(spans: list[tuple[int, int, str]], at: int) -> str:
    """The unit stated for a figure at a place in a line, or ""."""
    return next((unit for start, end, unit in spans if start <= at < end), "")


def money_spans(text: str, stated: Stated | None) -> list[tuple[int, int, str]]:
    """The cells of a table row, past its label, that hold amounts of a currency the row's label, the column's heading
    or the table's first heading cell names (`CURRENCY_NAMED`), as (start, end, "money")."""
    if not text.lstrip().startswith("|"):
        return []
    bars = [at for at, char in enumerate(text) if char == "|"]
    label = text[bars[0] + 1:bars[1]] if len(bars) > 1 else ""
    spans = []
    for index in range(1, len(bars) - 1):
        column = stated.money_columns[index] if stated and index < len(stated.money_columns) else False
        if currency_named(label) or column or (stated.money if stated else False):
            spans.append((bars[index] + 1, bars[index + 1], "money"))
    return spans


def scale_at(text: str, stated: Stated | None, start: int, end: int) -> str:
    """The unit a bare figure at text[start:end] of one line is in: written against it as a lowercase m or bn where
    the line holds amounts of a named currency (`money_spans`), as 46.3m under "Line (EUR)" is million; else the
    unit its line's label or its table states (`unit_spans`); else ""."""
    written = CASH_SCALE.match(text, end) if unit_at(money_spans(text, stated), start) else None
    return CASH_WORD[written.group("letter")] if written else unit_at(unit_spans(text, stated), start)


def bare_cell(finding: Finding, body: str) -> bool:
    """Whether what wasn't found is a bare figure in a cell past the row's label: one a table's unit could apply to."""
    return finding.kind == "number" and bool(BARE.fullmatch(finding.text)) and finding.start > body.find("|", 1) > 0


def in_stated_unit(finding: Finding, unit: str, held: assay_numbers.Evidence) -> bool:
    """Whether a bare figure the sources don't hold as written is one they hold in the unit its table states."""
    return not assay_numbers.number_findings(f"{finding.text} {unit}", held, POLICY)


# Shares claimed in words, as `assay_numbers.multiple_value` writes them: a source gives these as figures.
SHARE_WORDS = frozenset({"half of", "a third of", "one third of", "a quarter of", "one quarter of", "a fifth of",
                         "one fifth of", "a tenth of", "one tenth of", "two-thirds", "two thirds", "three-quarters",
                         "two-fifths", "three-fifths", "three fifths", "two fifths", "four-fifths", "four fifths"})


def why_missing(finding: Finding, urls: list[str], sources: Sources) -> str:
    """What Drillcore's looser figure test makes of a number the assay didn't find: at another scale, in the digits of
    a page that counts in ten-thousands, or nowhere in the cited text."""
    written = re.search(r"\d[\d,]*(?:\.\d+)?", finding.text)
    if not written:
        return "absent from the cited source text as written"
    # The digits as written, without the scale the assay applied: `figures` tries the scales itself.
    digits = written.group(0).replace(",", "")
    value, decimals = float(digits), len(digits.split(".")[1]) if "." in digits else 0
    for url in urls:
        chinese = sources.chinese(url)
        kind, _ = find_number(sources.numbers(url), value, decimals, chinese)
        if kind:
            if kind.startswith("cjk"):
                return (f"the cited page is in Chinese and holds these digits ({kind}), but not as this figure: no unit of "
                        "ten thousand or a hundred million beside them gives it this scale")
            if kind == "exact":
                return "the digits are in the cited source, but not read there as this kind of figure or at this scale"
            return (f"the cited source holds it at another scale or precision ({kind}); the measured policy shifts scale "
                    f"only for a figure written to {POLICY.figures} or more digits")
    return "absent from the cited source text"


def unfound(body: str, held: assay_numbers.Evidence, unit: str) -> list[Finding]:
    """What the assay doesn't find of a row's figures in what the sources hold, a bare cell passing as written or in
    the unit its table states."""
    found = assay_numbers.number_findings(body, held, POLICY)
    if unit:
        found = [finding for finding in found if not (bare_cell(finding, body) and in_stated_unit(finding, unit, held))]
    return found


def row_body(line: NoteLine, sources: Sources) -> str:
    """A row as the number check reads it. A figure converted at a rate written beside it, as $510M in "$510M (RMB
    3.7bn at 7.25)", is in no source: the arithmetic check recomputes it, and the amount and the rate are still held to
    the source here. A figure named in braces, as {Revenue 2025}, is a name, not a figure the row states."""
    body = formula.without_references(arithmetic_check.without_conversions(body_of(line, sources.urls[line.note])))
    return cjk.in_digits(assay_text.matchable(body))


# ---------------------------------------------------------------- a figure in the source, but said of something else

# A figure the source holds isn't yet a figure the source says of the thing the row names: an annual report that gives
# a competitor's revenue of $910.0 million holds the 910.0 a row writes as the company's own. So each figure a row
# writes to three digits or more is found in the source, and the words around it are read: when none of the row's
# words is within NEAR characters of any place the source states the figure, it's a warning (`not_near_label`). A short
# figure stands in a long source in too many places to say anything, and a row whose words are all common ones has
# nothing to look for, so neither is warned about. A word matches on its first five letters, so "spending" finds "spend".
#
# A percentage is placed from two digits: economic figures are rates such as 3.1% or 4.3%, and a release that gives an
# unemployment rate of 4.3% often gives other rates of 4.3% too. It's found as a percentage or as the bare number, and
# holds when any place it stands is near a word of the row. "Rate", "percent" and "points" are left out of those words,
# since in a statistical release they stand beside every figure.
NEAR = 250
STEM = 5
PERCENT_FIGURES = 2
LABEL_WORD = re.compile(r"[^\W\d_]{4,}")
# An abbreviation joined by an ampersand, R&D, M&A or P&L, names a line as much as "research" does, so a draft's sentence
# and a line of the notes are bound by it (`describing_words`). It's read as capitals, as a report writes it. A row of the
# notes isn't held to it beside its figure in a source (`unlabelled`): a filing as often spells it out, "Research and
# development, net", and a row whose only describing word is R&D would be warned about wrongly.
JOINED = re.compile(r"(?<![\w&])[A-Z]{1,2}&[A-Z]{1,2}(?![\w&])")
NOT_LABELS = frozenset((
    "about", "above", "according", "across", "after", "again", "against", "along", "also", "among", "approximately",
    "around", "based", "because", "been", "before", "being", "below", "between", "both", "came", "come", "compared",
    "could", "down", "during", "each", "else", "even", "ever", "every", "fell", "from", "further", "gained", "grew",
    "grow", "growth", "have", "having", "here", "higher", "increase", "increased", "decrease", "decreased", "into", "item",
    "items", "just", "less", "lower", "made", "make", "many", "more", "most", "much", "near", "nearly", "only", "other",
    "over", "owing", "previous", "prior", "reached", "reaching", "roughly", "rose", "same", "some", "such", "than", "that",
    "their", "them", "then", "there", "these", "they", "this", "those", "through", "total", "under", "until", "upon",
    "versus", "very", "were", "what", "when", "where", "which", "while", "will", "with", "within", "would", "year",
    "years", "yearly", "figure", "figures", "source", "sources", "note", "notes", "said", "says", "stated", "stood",
    "company", "january", "february", "march", "april", "june", "july", "august", "september", "october", "november",
    "december", "quarter", "quarters", "half", "first", "second", "third", "fourth", "full", "fiscal", "period", "ended",
    "ending", "rate", "rates", "percent", "percentage", "points", "basis",
))


def label_words(text: str) -> dict[str, str]:
    """The words a row describes its figures by, as {stem: word}: those of four letters or more that say what a figure
    is, not when it was or how it moved."""
    return {word.lower()[:STEM]: word for word in LABEL_WORD.findall(text) if word.lower() not in NOT_LABELS}


# Words that name the same measure, each read as the stem given: a draft's "employees" or "headcount" is the notes'
# "Staff" (#55). Whole words only: "Employment tribunal claims", "Employer contributions" and "Workflow automations"
# count no staff, and keep their own stems (#77). Only between a draft and the notes (`describing_words`); a row is
# looked for beside a source's words by `STAFF_WORDS`, whole words only.
SAME_MEASURE = {word: "staff" for word in (
    "employee", "employees", "employed", "headcount", "headcounts", "workforce", "workforces")}
# "Capital employed", as in a return on it, employs no one: its "employed" isn't read as staff.
CAPITAL_EMPLOYED = re.compile(r"\b(capital)\s+employed\b", re.I)
# Whole words that name a company's people, any of which stands for the others beside a figure in a source: a row's
# "Headcount ... 2,310" is the source's "2,310 employees" (`unlabelled`). Whole words, since "employment" and "employer"
# are other measures, and "staffing" may be a cost.
STAFF_WORDS = frozenset({"staff", "employee", "employees", "headcount", "headcounts", "workforce", "workforces",
                         "personnel", "people"})


def describing_words(text: str) -> dict[str, str]:
    """The words a draft's sentence or a line of the notes describes its figures by, as {stem: word}: `label_words`,
    and each abbreviation joined by an ampersand, such as R&D (`JOINED`). Words that name the same measure share a stem
    (`SAME_MEASURE`)."""
    found = {SAME_MEASURE.get(word.lower(), word.lower()[:STEM]): word
             for word in LABEL_WORD.findall(CAPITAL_EMPLOYED.sub(r"\1 capital", text)) if word.lower() not in NOT_LABELS}
    return {**found, **{word.lower(): word for word in JOINED.findall(text)}}


def unlabelled(claim: assay_numbers.Quantity, labels: dict[str, str], urls: list[str], sources: Sources) -> bool:
    """Whether a figure the sources hold stands, in every one of them, away from all the row's words. False when there
    is nothing to judge: a figure too short to place, or one the locator can't find (it was matched in a table's unit)."""
    if claim.figures < (PERCENT_FIGURES if claim.kind == "percent" else 3) or not labels:
        return False
    # A row naming the company's people is near any word that names them (`STAFF_WORDS`).
    staff = STAFF_WORDS if any(word.lower() in STAFF_WORDS for word in labels.values()) else frozenset()
    located = False
    for url in urls:
        text = sources.matchable(url)
        for start in sources.places(url, claim):
            located = True
            near = text[max(0, start - NEAR):start + NEAR].lower()
            if any(word[:STEM] in labels or word in staff for word in LABEL_WORD.findall(near)):
                return False
    return located


def numbers(lines: list[NoteLine], sources: Sources, units: dict[tuple[str, int], str] | None = None,
            headers: dict[tuple[str, int], list[str]] | None = None) -> Iterator[Result]:
    """The assay's number check on each sourced row, against the text of the sources that row cites, at the page or
    section a pinpoint names. A worked-out row is left to the arithmetic check, as `figures` leaves it, and its inputs
    to `inputs`. `units` is what `table_units` read: a bare cell in a table that states its unit passes as written or in
    that unit. `headers` are the cells of each table row's header, whose words describe its figures as much as the
    row's own label does. A figure whose digits are the source's at another
    scale is held to the scale each side states (`wrong_scale`), and one the source gives for another year to that
    year (`other_period`)."""
    for line in lines:
        if line.kind != "row" or line.section != "notes" or line.worked_out:
            continue
        body = row_body(line, sources)
        claims = assay_numbers.quantities(body, POLICY)
        if not claims:
            continue
        if line.own:
            yield Result("numbers", line.note, line.line_no, OWN_MEASURE, line.keys, "", OWN_SAID, line.text)
            continue
        if not line.keys:
            yield Result("numbers", line.note, line.line_no, "no_source_key", line.keys, "",
                         subject_said(line.subject) if line.subject else "the row cites no source", line.text)
            continue
        if not any(sources.urls[line.note].get(key) for key in line.keys):
            yield Result("numbers", line.note, line.line_no, "no_source_key", line.keys, "", sourcedb.no_address(line.keys), line.text)
            continue
        urls = sources.readable(line.note, line.keys)
        if not urls:
            yield Result("numbers", line.note, line.line_no, "source_text_unavailable", line.keys, "",
                         sources.unavailable_said(line.note, line.keys), line.text)
            continue
        unit = (units or {}).get((line.note, line.line_no), "")
        pinned, unread = {}, ""
        for pin in line.pins:
            for url in sources.urls[line.note].get(pin.key, []):
                if url in urls:
                    stretches, why = sources.region(url, pin)
                    if stretches is None:
                        unread = unread or f"{pin.shown()} not judged: {why}"
                    else:
                        pinned[url] = pin
        found = unfound(body, sources.evidence(urls, pinned), unit)
        elsewhere = {(f.start, f.text) for f in unfound(body, sources.evidence(urls), unit)} if pinned and found else None
        # A row can cite a source whose text isn't held beside one whose text is: a JSON data file not listed to be
        # read, or a page that refused. Its figures are then judged by the readable one alone, and one that came from
        # the other fails. It stays a failure, and says what wasn't read, so the cause isn't taken for a wrong figure.
        textless = sources.textless(line.note, line.keys) if found else []
        blind = (f"; {' and '.join(textless)} {'is' if len(textless) == 1 else 'are'} cited here too, but no text is held for "
                 f"{'it' if len(textless) == 1 else 'them'}, so the figure wasn't looked for there") if textless else ""
        for finding in found:
            if elsewhere is not None and (finding.start, finding.text) not in elsewhere:
                pin = next(iter(pinned.values()))
                yield Result("numbers", line.note, line.line_no, pages.status_for(pin), line.keys, finding.text,
                             f"{finding.kind} {finding.value}: in the cited source, but not at "
                             + ", ".join(f"{p.where} of {p.key}" for p in dict.fromkeys(pinned.values())), line.text)
                continue
            if finding.kind == "multiple" and finding.value in SHARE_WORDS:
                yield Result("numbers", line.note, line.line_no, "share_in_words", line.keys, finding.text,
                             f"{finding.text!r} is a share in words, not in the cited source in those words. A "
                             "source usually gives a share as a figure (49.6%, 1,204 of 2,410), which this can't tie to "
                             f"the words: check it by hand{blind}", line.text)
                continue
            also = f", nor as {finding.text} {unit}, the unit its table states" if unit and bare_cell(finding, body) else ""
            yield Result("numbers", line.note, line.line_no, "not_in_source", line.keys, finding.text,
                         f"{finding.kind} {finding.value}: {why_missing(finding, urls, sources)}{also}{blind}", line.text)
        missing = {finding.start for finding in found}
        header = (headers or {}).get((line.note, line.line_no), [])
        bound: list[Result] = []
        for claim in claims:
            if claim.start in missing:
                continue
            if why := wrong_scale(claim, body, header, urls, sources):
                bound.append(Result("numbers", line.note, line.line_no, "wrong_scale", line.keys, claim.text, why, line.text))
            elif why := other_period(claim, body, header, line.heading, urls, sources):
                bound.append(Result("numbers", line.note, line.line_no, "other_period", line.keys, claim.text, why, line.text))
        if not found and not bound:
            yield Result("numbers", line.note, line.line_no, "supported", line.keys, "", unread, line.text)
        yield from bound
        missing |= {claim.start for claim in claims if any(r.item == claim.text for r in bound)}
        labels = label_words(" ".join([body, *header]))
        for claim in claims:
            if claim.start not in missing and unlabelled(claim, labels, urls, sources):
                named = ", ".join(sorted(labels.values(), key=str.lower)[:5])
                yield Result("numbers", line.note, line.line_no, "not_near_label", line.keys, claim.text,
                             f"the source holds it, but none of the row's words ({named}) is within {NEAR} characters of "
                             "it there, so it may be a figure for something else", line.text)


# ---------------------------------------------------------------- a figure's scale and period, as the source gives it

# A figure the source holds at another scale is right when the source states its own scale apart from the figure, as a
# table in thousands does, and the note restates it in millions. It isn't right when the note gives it a scale and the
# source, beside the very figure, gives another: "$43.8bn" for a source's "$43.8 million", or 1,284,617 in a note's
# table in $M for a source's table in thousands. So each figure the measured policy found only at another scale is
# read on both sides for the scale its own words state (`written_scale`), or for a bare cell the unit its table states,
# and fails (`wrong_scale`) when every place the source gives it states a scale and none comes to the note's value. A
# place whose scale the source doesn't state, such as a bare figure in prose, may be the one meant, so nothing fails.
#
# A table's "except per share amounts" means its unit doesn't reach every row. A row named for a per-share figure, a
# ratio, a rate or a count, in the note or the source, is then read as stating no scale.
SCALE_WORD = {3: "thousand", 6: "million", 9: "billion", 12: "trillion"}
EXCEPTED = frozenset({"eps", "pershare", "share", "staff", "ratio", "margin", "rate", "number", "count", "unit", "per"})
# How many places in a source are read for what stands around a figure, as `figures` reads them (`sourcedb.MOST_PLACES`).
MOST_PLACES = 60


def written_scale(quantity: assay_numbers.Quantity) -> int | None:
    """The power of ten a figure's own words scale it by: 6 for $43.8M or 43.8 million, 0 for a bare 1,284,617. None
    for what isn't a plain number, or one written with a letter after a space, such as 212 K, which may be a unit, or
    a number in cents, which is 62 or $0.62 as the other side writes it."""
    if quantity.kind != "number" or quantity.amount is None or quantity.spaced or quantity.cents:
        return None
    digits = digits_of(quantity.text)
    if digits is None:
        return None
    return next((power for power in (0, 3, 6, 9, 12) if digits.scaleb(power) == abs(quantity.amount)), None)


def as_scaled(quantity: assay_numbers.Quantity, power: int) -> tuple[Decimal, Decimal]:
    """A figure's value at a scale, and how far a rounding of it may be off: half its last written digit."""
    digits = digits_of(quantity.text) or Decimal(0)
    exponent = int(digits.as_tuple().exponent) + power
    return digits.scaleb(power), Decimal(5).scaleb(exponent - 1)


# Words in a row's label that give its figures a scale of their own, "Square footage (in thousands)", "Subscribers
# ('000)", which a table's unit doesn't override.
SCALE_HINT = re.compile(r"thousand|million|billion|'000|\b000s?\b|\(000\)|\bmn\b|\bbn\b", re.I)
PER = re.compile(r"\bper\b|\bAD[SR]s?\b|%", re.I)


def excepted(label: str) -> bool:
    """Whether a row's label names a figure a table's unit may not reach: a per-share figure, a ratio, a rate, a
    margin or a count, or one with a scale of its own (`SCALE_HINT`)."""
    return bool(measures.label_words(label) & EXCEPTED or PER.search(label) or SCALE_HINT.search(label))


def note_scale(claim: assay_numbers.Quantity, body: str, header: list[str]) -> tuple[int, str, bool] | None:
    """The scale a note gives a figure, as (power, how, whether it's money): written against it, or for a bare cell
    past the row's label, the unit and currency its row's label, its column's heading or its table's first heading
    cell states. None when the note states none, or a table's unit may not reach the row (`excepted`)."""
    power = written_scale(claim)
    if power:
        return power, "", bool(re.search(MONEY, claim.text))
    if power != 0 or not body.startswith("|") or not BARE.fullmatch(claim.text):
        return None
    cells = body.split("|")
    column = body.count("|", 0, claim.start) - 1
    label = cells[1] if len(cells) > 2 else ""
    if column < 1:
        return None
    for stating, where in ((label, "its row's label"), (header[column] if column < len(header) else "", "its column's heading"),
                           (header[0] if header else "", "its table's heading")):
        unit = unit_stated(stating)
        if unit:
            if where != "its row's label" and excepted(label):
                return None
            return assay_numbers.SCALE[unit], f", as {where} states", bool(re.search(MONEY, stating))
    return None


def source_scale(text: str, quantity: assay_numbers.Quantity, money: bool) -> tuple[int, str] | None:
    """The scale a source gives a figure where it stands, as (power, how): written against it, or for a bare cell of a
    table, the unit the table states. A table's unit is taken only for a figure the note gives as money, and not for a
    row it may not reach (`excepted`). None when it states none there."""
    power = written_scale(quantity)
    if power:
        return power, ""
    if power is None or not money:
        return None
    unit, stating = measures.source_unit(text, quantity.start)
    if not unit or excepted(measures.source_context(text, quantity.start, quantity.end).label):
        return None
    return assay_numbers.SCALE[unit], f" under {stating[:60]!r}"


def places_of(claim: assay_numbers.Quantity, urls: list[str], sources: Sources) -> list[tuple[str, assay_numbers.Quantity]]:
    """Every place the sources give a figure, as the measured policy finds it, with the quantity there."""
    return [(url, sources.quantity_at(url, start)) for url in urls for start in sources.places(url, claim)]


def wrong_scale(claim: assay_numbers.Quantity, body: str, header: list[str], urls: list[str], sources: Sources) -> str:
    """Why a figure is the source's digits at a scale the source contradicts, or "" when it isn't, or can't be told."""
    said = note_scale(claim, body, header)
    if said is None:
        return ""
    value, slack = as_scaled(claim, said[0])
    found = places_of(claim, urls, sources)
    if not found or len(found) > MOST_PLACES:
        return ""
    first = ""
    for url, there in found:
        given = source_scale(sources.matchable(url), there, said[2])
        if given is None:
            return ""
        other, other_slack = as_scaled(there, given[0])
        if abs(value - other) <= max(slack, other_slack):
            return ""
        first = first or (f"the note's {claim.text} is in {SCALE_WORD.get(said[0], f'10^{said[0]}')}s{said[1]}, but the "
                          f"source gives {there.text}{given[1]}, in {SCALE_WORD.get(given[0], 'units') if given[0] else 'units'}"
                          "s: the right digits at another scale")
    return first


# A figure the source gives for one full year, set in a note's column or clause for another, is the commonest error the
# number check passes: last year's figure in this year's column (#51). Only what can't be read two ways fails
# (`other_period`). On the note's side, a table column headed by a year and nothing else, or a clause that names one
# year, with nothing of comparison, a part of a year, an opening balance, a split year ("2024/25") or a month other
# than December in it. On the source's side, every place the figure stands must be a table cell whose column's
# heading names one year and nothing else, as `measures.table_year` reads it, of the same basis (fiscal or neither),
# and not the note's; or a sentence whose clause names one year that is the figure's own, not a base or a bound ("7%
# above 2024", "in 2024 and 2025, respectively", "since 2021"), as `prose_year` reads it; or a figure directly before a
# comparative in brackets for the note's year, "£58.4m (2024: £51.7m)", as `measures.before_comparative` reads it.
BOUNDARY = re.compile(r"\b(?:beginning|start|opening|brought forward|brought fwd|b/f|bfwd|commencement|going into)\b"
                      r"|\bJan(?:uary)?\.?\s+1\b|\b1(?:st)?\s+Jan(?:uary)?\b|\b0?1[/.]0?1[/.]|prior[\s-]year\s+clos", re.I)
# What makes a note's clause about more than one period, or less than one year, so the year it names may not be the
# figure's: a comparison, a span, a part of a year or a split year.
NOT_ONE_YEAR = re.compile(r"\b(?:respectively|over|above|below|than|since|between|through|until|versus|vs|compared|against"
                          r"|from|relative|prior|previous|earlier|ago|before|after|change|growth|grew|rose|fell)\b"
                          r"|(?:19|20)\d{2}\s*[/-]\s*\d{2}\b|\bQ[1-4]\b|\bH[12]\b", re.I)


# In a source's prose, the words that make a year a base or a bound rather than the figure's own: before it ("7% above
# 2024", "since 2021", "over 2024", "between 2023 and 2025"), or between the figure and it ("$812.4 million compared
# with 2024").
BASE_BEFORE = re.compile(r"\b(?:since|over|above|below|than|between|through|until|till|by|vs|versus|against|from|to|and"
                         r"|on|after|before|beyond|relative|ahead|behind|of)\W+(?:\w+\W+)?$", re.I)
BASE_BETWEEN = re.compile(r"\b(?:compared|comparison|versus|vs|against|than|above|below|over|since|from|relative|up|down"
                          r"|higher|lower|increase|decrease|change|growth|respectively)\b", re.I)


def prose_year(text: str, start: int, end: int) -> measures.Period | None:
    """The one whole year a source's sentence gives a figure for, read only where it can't be read two ways: its clause
    names one year and holds no other figure, the year isn't a base or a bound (`BASE_BEFORE`, `BASE_BETWEEN`), and
    the sentence says nothing of "respectively", a part of a year, a month other than December or an opening balance."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start:len(text) if line_end < 0 else line_end]
    at, until = start - line_start, end - line_start
    low, high = measures.clause(line, at, until)
    sentence_low = max(line.rfind(". ", 0, at) + 1, 0)
    sentence_high = line.find(". ", until)
    sentence = line[sentence_low:len(line) if sentence_high < 0 else sentence_high]
    if re.search(r"respectively", sentence, re.I) or measures.NOT_WHOLE_YEARS.search(sentence) or BOUNDARY.search(sentence):
        return None
    spans = measures.period_spans(line[low:high])
    if len(spans) != 1 or not full_year(spans[0][2]):
        return None
    year_low, year_high = spans[0][0] + low, spans[0][1] + low
    others = [q for q in assay_numbers.quantities(line[low:high], POLICY) if not (low + q.start <= at < low + q.end)]
    if others or re.search(r"(?:19|20)\d{2}\s*[/-]\s*\d{2}\b", line[low:high]):
        return None
    between = line[until:year_low] if year_low >= until else line[year_high:at]
    if BASE_BEFORE.search(line[low:year_low]) or BASE_BETWEEN.search(between):
        return None
    return spans[0][2]


def full_year(period: measures.Period) -> bool:
    """Whether a period is a year, whole, with nothing said of a quarter, a half, a month or another length."""
    return bool(period.year) and not period.part and period.months in (None, 12)


def note_period(claim: assay_numbers.Quantity, body: str, header: list[str], heading: str) -> measures.Period | None:
    """The one whole year a note gives a figure for by its own words, read only where it can't be read two ways: a
    table column headed by a year and nothing else (`measures.year_cell`), or a clause naming one year and nothing of
    comparison or of a part of a year (`NOT_ONE_YEAR`). None otherwise, or when its section's heading names a part of a
    year."""
    if any(not full_year(period) for period in measures.periods(heading) if period.year or period.months or period.split):
        return None
    if body.startswith("|"):
        column = body.count("|", 0, claim.start) - 1
        label = body.split("|")[1] if body.count("|") > 1 else ""
        if column < 1 or column >= len(header) or re.search(r"\d", label):
            return None
        said, words = measures.year_cell(header[column]), label + " " + " ".join(header)
    else:
        low, high = measures.clause(body, claim.start, claim.end)
        words = body[low:high]
        found = measures.periods(words)
        said = found[0] if len(found) == 1 and full_year(found[0]) else None
        if "respectively" in body.lower():
            return None
    if said is None or BOUNDARY.search(words) or NOT_ONE_YEAR.search(words) or measures.NOT_WHOLE_YEARS.search(words):
        return None
    return said


def other_period(claim: assay_numbers.Quantity, body: str, header: list[str], heading: str, urls: list[str],
                 sources: Sources) -> str:
    """Why a figure is one the source gives only for another full year, or "" when it isn't, or can't be told."""
    said = note_period(claim, body, header, heading)
    if said is None:
        return ""
    found = places_of(claim, urls, sources)
    if not found or len(found) > MOST_PLACES:
        return ""
    given: list[str] = []
    for url, there in found:
        text = sources.matchable(url)
        if BOUNDARY.search(measures.source_context(text, there.start, there.end).label):
            return ""
        period = measures.table_year(text, there.start) or prose_year(text, there.start, there.end)
        if period is None:
            # "£58.4m (2024: £51.7m)": whatever 58.4 is, the source gives 2024 another figure (#79).
            before = measures.before_comparative(text, there.start, there.end)
            if before is None or said.basis or before.year != said.year:
                return ""
            given.append(f"before a comparative for {before.shown()}, so for another year")
        elif period.basis != said.basis or measures.differ(said, period) != "year":
            return ""
        else:
            given.append(f"for {period.shown()}")
    shown = ", ".join(dict.fromkeys(given))
    return f"the source gives it {shown}, where the note says {said.shown()}"


# ---------------------------------------------------------------- the inputs of a worked-out figure

# A working can recompute and still start from figures nobody can find: "+12.0% (640.2 against 571.6)" is right
# arithmetic whatever 640.2 and 571.6 are. So each input of a worked-out row's working must be traced: written in a row
# of the notes whose number check found it in its source, the result of another worked-out row that recomputes, or held
# by a source the worked-out row cites itself. An input that is none of these is a warning (`input_not_traced`), and one
# written only in a row the number check couldn't judge, for want of a source or its text, isn't judged either
# (`input_not_judged`). A small whole number (12 or under) and a power of ten are constants of the arithmetic, such as
# months or a unit, and aren't traced. An input is matched on the number it writes, its sign, currency, scale and
# percent sign aside, wherever in the notes it's written: 9.6% is the 9.6 of a row, but 0.096 isn't, and the warning
# says so when a row gives as a percentage what the input writes as a fraction (`as_written`). A row's figure in cents
# is matched in whole units too, as the number check reads it: 0.62 is the 62 cents of a row.
DIGITS = re.compile(r"\d[\d,]*(?:\.\d+)?")
POWER_OF_TEN = re.compile(r"10*")


def digits_of(text: str) -> Decimal | None:
    """The first number a figure writes, as its digits alone: no sign, currency, scale or percent sign."""
    found = DIGITS.search(text)
    if not found:
        return None
    try:
        return Decimal(found.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def constant(written: str) -> bool:
    """Whether an input is a constant of the arithmetic rather than a figure: a small whole number or a power of ten."""
    value = digits_of(written)
    if value is None or "%" in written or value != value.to_integral_value():
        return False
    return value <= 12 or bool(POWER_OF_TEN.fullmatch(str(int(value))))


def traced_figures(lines: list[NoteLine], sources: Sources, checked: list[Result],
                   workings: list[arithmetic_check.Result]) -> tuple[set[Decimal], set[Decimal], set[Decimal]]:
    """The figures the notes have traced: each figure of a row the number check judged, but those it didn't find, and
    the result of each worked-out row that recomputes. Then the figures of rows it couldn't judge, for want of a source
    or its text: an input taken from one of those isn't judged either. Then those of the first that a row writes as a
    percentage, for the warning of an input that writes one as a fraction (`as_written`)."""
    # A row the check judged gave a pass, or a failure for each figure it didn't find (in the source, or at its pinpoint).
    judged = {(r.note, r.line_no) for r in checked if r.status == "supported" or r.verdict == FAIL}
    unjudged = {(r.note, r.line_no) for r in checked if r.verdict == NOT_JUDGED}
    failed: dict[tuple[str, int], set[Decimal | None]] = {}
    for r in checked:
        if r.verdict == FAIL:
            failed.setdefault((r.note, r.line_no), set()).add(digits_of(r.item))
    traced: set[Decimal] = set()
    waiting: set[Decimal] = set()
    percents: set[Decimal] = set()
    for line in lines:
        where = (line.note, line.line_no)
        if where in judged or where in unjudged:
            for claim in assay_numbers.quantities(row_body(line, sources), POLICY):
                value = digits_of(claim.text)
                if value is not None and value not in failed.get(where, set()):
                    (traced if where in judged else waiting).add(value)
                    if (whole := claim.whole()) is not None:  # 62 cents is the 0.62 a working writes.
                        (traced if where in judged else waiting).add(whole[1])
                    if where in judged and "%" in claim.text:
                        percents.add(value)
    worked_out = {(line.note, line.line_no) for line in lines if line.worked_out}
    for working in workings:
        value = digits_of(working.stated)
        if working.status == "ok" and (working.note, working.line) in worked_out and value is not None:
            traced.add(value)
    return traced, waiting - traced, percents


def inputs(lines: list[NoteLine], sources: Sources, checked: list[Result],
           workings: list[arithmetic_check.Result]) -> Iterator[Result]:
    """Each worked-out row's working, with its inputs traced: one pass when every input is, and a warning for each one
    that isn't. `checked` are the number check's results, which say which rows' figures were found in their sources."""
    traced, waiting, percents = traced_figures(lines, sources, checked, workings)
    by_line = {(line.note, line.line_no): line for line in lines if line.worked_out and line.section == "notes"}
    for working in workings:
        line = by_line.get((working.note, working.line))
        if line is None or not working.inputs:
            continue
        urls = sources.readable(line.note, line.keys) if line.keys else []
        held = sources.evidence(urls) if urls else None
        loose = [written for written in working.inputs if not constant(written) and digits_of(written) not in traced
                 and not (held and not assay_numbers.number_findings(written, held, POLICY))]
        if not loose:
            yield Result("numbers", line.note, line.line_no, "inputs_traced", line.keys, working.item, "", line.text)
        for written in loose:
            if digits_of(written) in waiting:
                yield Result("numbers", line.note, line.line_no, "input_not_judged", line.keys, written,
                             f"an input of {working.item}, written in a row the number check couldn't judge, for want of "
                             "a source or its text", line.text)
                continue
            cited = "nor in a source the line cites" if urls else "and the line cites no source with text to hold it"
            yield Result("numbers", line.note, line.line_no, "input_not_traced", line.keys, written,
                         f"an input of {working.item}, but not in any row of the notes the number check judged, {cited}"
                         + as_written(written, percents), line.text)


def as_written(written: str, percents: set[Decimal]) -> str:
    """What to add to the warning of an input written as a fraction, 0.096, when a row the number check judged writes
    a hundred times it as a percentage, 9.6%: an input is matched on the number it writes, so the two aren't matched.
    The row's figure may be another rate, so the warning says what to do only if it's this one."""
    value = digits_of(written)
    if value is None or "%" in written or not 0 < value < 1 or value * 100 not in percents:
        return ""
    shown = format((value * 100).normalize(), "f")
    return (f"; a row the number check judged gives {shown}%, and an input is matched on the number it writes: if "
            f"{written} is that rate, write it as {shown}% here")


# What `check` keeps of how many figures failed against such a page, for `status` to say what to do about them.
CODE_FAILED = "advice: failed against a code repository"
OWN_ADVICE = ("if they're the notes' own measurements, as counts of commits or test results, mark their heading or the "
              "table's lead-in (MEASURED), and they aren't held to the page they link")


def failed_against_code(results: list[Result], known: dict[str, dict[str, list[str]]]) -> int:
    """How many figures failed against a source that is a code repository's page (`sourcedb.CODE_HOST`), alone: a link that
    names what the notes measured, more often than a source for the figure."""
    def code(r: Result) -> bool:
        urls = [url for key in r.keys for url in known.get(r.note, {}).get(key, [key])]
        return bool(urls) and all(sourcedb.CODE_HOST.search(url) for url in urls)
    return sum(r.check == "numbers" and r.verdict == FAIL and code(r) for r in results)


def marked_and_cited(lines: list[NoteLine]) -> Iterator[Result]:
    """A warning for each line marked MEASURED or OWN that cites a source of its own as well (`sourcedb.cites_itself`):
    its figures are judged against that source, the marker notwithstanding, and one of the two is wrong."""
    for line in lines:
        if line.marked_but_cited and line.section == "notes":
            cited = ", ".join(line.keys)
            yield Result("citations", line.note, line.line_no, "marked_but_cited", line.keys, cited,
                         f"the line is marked as the notes' own measurements, but cites {cited}, so its figures were "
                         "judged against that source. If they're the notes' own, take the citation away; if they're "
                         "the source's, take the marker away", line.text)


def subject_said(url: str) -> str:
    """Why a row whose first cell is a link, and that cites nothing else, isn't judged (`sourcedb.subject_link`)."""
    return (f"the row cites no source: the link in its first cell, {url}, names what the row is about, not where its "
            "figures come from. Cite their source elsewhere on the row, or, if they're the notes' own measurements, "
            "mark its heading or the table's lead-in (MEASURED)")


# ---------------------------------------------------------------- all four

# ---------------------------------------------------------------- sections

# What a line of the notes came to, from the results of the checks that read the sources, best first: held to a
# source (judged against its text, whether it passed or not), waiting on a source whose text isn't held, citing no
# source, or a working with an input traced to nothing, which was looked for and not found. A line with none of these
# was given nothing to judge against a source.
HELD, WAITING, UNSOURCED, UNTRACED = "held", "waiting", "unsourced", "untraced"
WAITING_ON = frozenset({"source_text_unavailable", "input_not_judged"})
# A worked-out row counts once its inputs are traced. One whose inputs aren't rests on nothing a source holds.
NOT_HELD = frozenset({"input_not_traced"})


def line_states(results: list[Result]) -> dict[tuple[str, int], str]:
    """What each line of the notes came to against its sources, by note and line number."""
    rank = {HELD: 0, WAITING: 1, UNSOURCED: 2, UNTRACED: 3}
    states: dict[tuple[str, int], str] = {}
    for r in results:
        if r.check not in AGAINST_SOURCES or r.status in DECLARED:
            continue
        if r.status in NOT_HELD:
            state = UNTRACED
        elif r.status in WAITING_ON:
            state = WAITING
        elif r.status == "no_source_key":
            state = UNSOURCED
        elif VERDICT[r.status] == NOT_JUDGED:
            continue
        else:
            state = HELD
        here = (r.note, r.line_no)
        if here not in states or rank[state] < rank[states[here]]:
            states[here] = state
    return states


def against_sources(r: Result) -> bool:
    """Whether a result is one of those that hold a line to a source's text, judged or not. What the workspace says
    isn't judged (`DECLARED`) isn't, and nor is an input traced to nothing (`NOT_HELD`): it's a warning that nothing
    holds the input, so a run whose only results are those judged nothing."""
    return r.check in AGAINST_SOURCES and r.status not in DECLARED and r.status not in NOT_HELD


def judgeable(line: NoteLine) -> bool:
    """Whether a line is one a check could judge: a row or prose, not a heading, in the notes rather than a Sources list."""
    return line.kind in ("row", "prose") and line.section == "notes"


def header_rows(text: str) -> set[int]:
    """The line numbers of each table's header row in a note's text: a row with a divider under it."""
    lines = text.splitlines()
    return {number for number, line in enumerate(lines, 1) if line.strip().startswith("|") and number < len(lines)
            and re.fullmatch(r"\|[\s\-:|]+\|", lines[number].strip())}


def passages(lines: list[NoteLine], headers: set[tuple[str, int]]) -> list[list[NoteLine]]:
    """The lines a check could judge, as a reader reads them: a row or a bullet, or a paragraph, whose wrapped lines
    are one. A line of prose straight after one of prose or a bullet, with no blank between, goes on with it, as
    Markdown reads it. A table's header row names what's below it, and is none."""
    found: list[list[NoteLine]] = []
    for line in lines:
        if not judgeable(line) or (line.note, line.line_no) in headers:
            continue
        last = found[-1][-1] if found else None
        if (line.kind == "prose" and last is not None and last.note == line.note and last.line_no == line.line_no - 1
                and not last.text.startswith("|")):
            found[-1].append(line)
        else:
            found.append([line])
    return found


def nothing_judged(ws: Workspace, lines: list[NoteLine], results: list[Result]) -> int:
    """How many lines of the notes hold nothing the checks judge against a source: no quotation, and no figure in a row,
    or one only of a kind they don't hold to a source. A working whose input was looked for and traced to nothing was
    judged, and isn't among them. Prose that paraphrases a source, or claims more than it says, is
    among them, and only a reader can hold it to its source. A paragraph wrapped across lines of the file is one line,
    as a reader sees it, and neither a table's header row nor a line leading into the rows below it, as "COMPUTED from
    the table above:" does, is one: what they say is in the rows."""
    states = line_states(results)
    headers = {(path.name, number) for path in note_files(ws) for number in header_rows(path.read_text(encoding="utf-8"))}
    after = {(line.note, line.line_no): following for line, following in zip(lines, lines[1:], strict=False)
             if following.note == line.note}

    def leads_in(passage: list[NoteLine]) -> bool:
        last = passage[-1]
        following = after.get((last.note, last.line_no))
        return last.kind == "prose" and last.text.endswith(":") and following is not None and following.kind == "row"
    # A row the notes give as their own measurements says where its figures come from: they're the notes' own.
    own = {(r.note, r.line_no) for r in results if r.status == OWN_MEASURE}
    return sum(not leads_in(passage) and not any((line.note, line.line_no) in states or (line.note, line.line_no) in own
                                                 for line in passage)
               for passage in passages(lines, headers))


def unread_sources(ws: Workspace, con: sqlite3.Connection, failing: bool = False) -> list[tuple[str, str, str]]:
    """Each address the notes cite whose text isn't held, with what stands between it and its text, as (address, kind,
    what to do) in the order the notes cite them (`citations.url_problem`). An address whose citation fails, as one
    with nothing at it, is left to its failure, which says as much, unless `failing`: a command that doesn't list the
    failures, as `figures` doesn't, names those too."""
    found: list[tuple[str, str, str]] = []
    # An address written outside any entry counts only where a line with a figure or a quotation cites it.
    claimed = sourcedb.claimed_addresses(ws, con)
    for url in dict.fromkeys(url for url, key in con.execute(
            "SELECT url, source_key FROM sources WHERE origin IN ('cited', 'r_page') AND (source_key IS NOT NULL OR"
            " origin='cited') ORDER BY id") if key is not None or url in claimed):
        problem = citation_check.url_problem(ws, con, url)
        if problem is not None and (VERDICT[problem[1]] == NOT_JUDGED or failing):
            found.append((url, problem[1], problem[2]))
    return found


def under(section: sections.Section, states: dict[tuple[str, int], str]) -> Counter[str]:
    """How many lines under a section's heading came to each state, and how many to none."""
    return Counter(states.get((line.note, line.line_no), "") for line in section.body)


def said_under(counts: Counter[str]) -> str:
    total = sum(counts.values())
    parts = [f"{counts[HELD]} held to a source" if counts[HELD] else "",
             f"{counts[WAITING]} waiting on a source with no text held" if counts[WAITING] else "",
             f"{counts[UNSOURCED]} citing no source" if counts[UNSOURCED] else "",
             f"{counts[UNTRACED]} worked out from an input traced to nothing" if counts[UNTRACED] else "",
             f"{counts['']} with nothing the checks judge against a source" if counts[""] else ""]
    return f"Under it: {total} line{'' if total == 1 else 's'}" + (": " + ", ".join(p for p in parts if p) if total else "")


def coverage(ws: Workspace, lines: list[NoteLine], results: list[Result]) -> Iterator[Result]:
    """For each section the workspace's `[[check.sections]]` rules name, whether enough lines under its heading were
    held to a source. Nothing when the workspace names none."""
    rules = sections.rules(ws)
    if not rules:
        return
    states = line_states(results)
    notes = [path.name for path in note_files(ws)]
    for rule in rules:
        covered = [note for note in notes if rule.covers(note)]
        if not covered:
            yield Result("sections", "", 0, "unused_rule", (), ", ".join(rule.notes),
                         f"{rule.said()} covers {', '.join(rule.notes)}, which match{'es' if len(rule.notes) == 1 else ''} no note", "")
            continue
        for note, heading, found in sections.sections(rule, covered, lines):
            if not found:
                yield Result("sections", note, 0, "section_missing", (), heading,
                             f"no heading in the note matches, though {rule.said()} names it for this note", "")
            for section in found:
                counts = under(section, states)
                least = rule.min_sourced
                if counts[HELD] >= least:
                    status = "covered"
                elif counts[HELD] + counts[WAITING] >= least:
                    status = "section_not_judged"
                else:
                    status = "thin"
                yield Result("sections", note, section.heading.line_no, status, section.keys, heading,
                             f"{counts[HELD]} of {least} line{'' if least == 1 else 's'} held to a source. {said_under(counts)}",
                             section.text)


def results(ws: Workspace, con: sqlite3.Connection, workings: list[arithmetic_check.Result] | None = None,
            sources: Sources | None = None) -> list[Result]:
    """Run every check and return every result, writing no report. The notes are read afresh first, their URLs
    recorded as `sources` records them, as `drillcore citations` does. `workings` are the arithmetic check's own
    results, when the caller has them already. `sources` is what an earlier run read of the sources, for a caller that
    knows their text and the keys that lead to them haven't changed since; reading a long filing takes seconds."""
    record_sources(ws, con)
    lines = list(note_lines(ws, con))
    sources = sources or Sources(ws, con)
    workings = arithmetic_check.check(ws) if workings is None else workings
    headers = {(path.name, line_no): header for path in note_files(ws)
               for line_no, header in table_headers(path.read_text(encoding="utf-8")).items()}
    checked = list(numbers(lines, sources, table_units(ws), headers))
    found = [*citations(ws, lines, sources), *marked_and_cited(lines), *quotations(ws, lines, sources), *arithmetic(workings, lines),
             *checked, *inputs(lines, sources, checked, workings)]
    found += coverage(ws, lines, found)
    return waive(found, waivers.Ledger(ws, con))


def run(ws: Workspace, con: sqlite3.Connection) -> list[Result]:
    """Run every check, write data/research_checks.csv with each result that didn't pass, and return them all."""
    found = results(ws, con)
    ws.data.mkdir(parents=True, exist_ok=True)
    with (ws.data / REPORT).open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["check", "verdict", "status", "note_file", "line_no", "source_keys", "item", "detail", "row_text", "waiver"])
        writer.writerows([r.check, r.verdict, r.status, r.note, r.line_no, ",".join(r.keys), r.item, r.detail, r.row_text[:600], r.waiver]
                         for r in found if r.verdict != PASS)
    return found


def waive(results: list[Result], ledger: waivers.Ledger) -> list[Result]:
    """The results with each failure or warning a waiver accepts marked as waived. A waiver that has lapsed leaves its
    finding as it was and adds a warning saying what changed, and one that matched nothing adds a warning of its own,
    both under the check "waivers"."""
    out: list[Result] = []
    for result in results:
        # A section's waiver is held to every line of the section, which its result carries as its text.
        text = result.row_text if result.check == "sections" else None
        decision = ledger.decide(result.check, result.note, result.line_no, result.item, result.keys, text) \
            if result.verdict in (FAIL, WARN) else None
        if decision and not decision.lapsed:
            result = replace(result, waiver=decision.waiver.said())
        out.append(result)
        if decision and decision.lapsed:
            out.append(Result("waivers", result.note, result.line_no, "lapsed_waiver", result.keys, result.item,
                              waivers.lapsed_message(decision), result.row_text))
    for waiver in ledger.unused():
        out.append(Result("waivers", waiver.note, waiver.line_no or 0, "unused_waiver", (), waiver.item,
                          waivers.unused_message(waiver), ""))
    return out


def tally(results: list[Result]) -> Counter[tuple[str, str, str]]:
    """How many results each check gave, by verdict and status."""
    return Counter((r.check, r.verdict, r.status) for r in results)
