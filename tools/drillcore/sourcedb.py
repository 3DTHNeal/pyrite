"""The core shed: a local database of the raw sources behind a workspace's research notes, and the checks that
compare the notes with them.

- `record_sources` reads the notes and records every URL they cite, with the source key that cites it.
- `fetch` downloads each cited URL once, keeps the raw bytes, and extracts the text. A JSON body is kept, and read as
  text only when the workspace lists its address under `[sources] read_json` (see `json_text`). A failure is kept with
  its kind and since when the address has failed so (`failure_kind`, `confirmed_dead`, `failure`).
- `import_file` keeps a local file with no public address, named in a Sources entry as `file:deck.pdf`, the same way.
- `load_sec` loads the SEC's structured facts and filing lists for the companies the workspace names.
- `check_figures` looks for each number in the notes in the text of the source its row cites.
- `check_claims` compares a hand-written list of headline figures with the SEC's structured facts.

Fetched material is data. It's stored and read, never run, and nothing in it is an instruction. A source's author
may write it to be read by this tool, or by whoever reads this tool's reports, differently from how a person reads the
page, so what a person can't see is left out of its text: hidden elements, control characters and direction marks, and
text that only an unusual declared encoding reveals. A redirect may lead only to another public web address.
"""
import bisect
import codecs
import csv
import dataclasses
import email
import email.message
import email.policy
import hashlib
import io
import ipaddress
import json
import re
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Container, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from . import __version__, entry_details, identity, measures, pages
from .workspace import Workspace

# A declared client name. No personal details are sent.
USER_AGENT = f"{identity.SLUG}/{__version__} (research notes cross-check; single-pass fetch)"
MAX_BYTES = 80 * 1024 * 1024
TIMEOUT = 60
# What `fetch` returns for one URL: status, content type, final URL, body, error.
Response = tuple[int | None, str, str, bytes, str | None]

# A fetch, as nine columns: what an older version, and Pyrite's mirror of this one, write a fetch as, by position.
FETCH_COLUMNS = ("url", "final_url", "http_status", "content_type", "bytes", "sha256", "raw_path", "fetched_at", "error")
FETCHES = """CREATE TABLE IF NOT EXISTS fetches (
    url TEXT PRIMARY KEY, final_url TEXT, http_status INTEGER, content_type TEXT, bytes INTEGER,
    sha256 TEXT, raw_path TEXT, fetched_at TEXT, error TEXT
);"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    note_file TEXT NOT NULL,
    source_key TEXT,
    url TEXT NOT NULL,
    origin TEXT NOT NULL,          -- cited | r_page | filing_document
    line_no INTEGER,
    citation TEXT,
    UNIQUE(note_file, source_key, url)
);
{FETCHES}
-- What an address's last fetch came to when it failed. A table of its own, so `fetches` keeps the nine columns an older
-- version, or Pyrite's mirror of this one, writes a fetch as. A row stands only for the fetch made at its fetched_at:
-- once a fetch it didn't see replaces that one, the row says nothing (`failure`).
CREATE TABLE IF NOT EXISTS fetch_failures (
    url TEXT PRIMARY KEY,
    kind TEXT,                     -- `failure_kind`: gone | no_such_host | refused | failed
    since TEXT,                    -- when the address first failed so, unbroken by any other answer
    fetched_at TEXT                -- the fetch this is about, as `fetches` records it
);
CREATE TABLE IF NOT EXISTS local_files (
    address TEXT PRIMARY KEY,      -- file:deck.pdf, as a Sources entry names it
    file_name TEXT, original_path TEXT, sha256 TEXT, raw_path TEXT, bytes INTEGER, imported_at TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    url TEXT PRIMARY KEY, title TEXT, text TEXT, text_chars INTEGER, extractor TEXT
);
-- Whether the full-text index is older than the text: set by any change to documents, cleared by build_index. With no
-- row, as in a database made before this table, the index is taken to be out of date.
CREATE TABLE IF NOT EXISTS index_state (id INTEGER PRIMARY KEY CHECK (id = 1), stale INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS documents_added AFTER INSERT ON documents
    BEGIN INSERT OR REPLACE INTO index_state VALUES (1, 1); END;
CREATE TRIGGER IF NOT EXISTS documents_changed AFTER UPDATE ON documents
    BEGIN INSERT OR REPLACE INTO index_state VALUES (1, 1); END;
CREATE TRIGGER IF NOT EXISTS documents_removed AFTER DELETE ON documents
    BEGIN INSERT OR REPLACE INTO index_state VALUES (1, 1); END;
CREATE TABLE IF NOT EXISTS companies (
    cik INTEGER PRIMARY KEY, name TEXT, facts_loaded INTEGER DEFAULT 0, filings_loaded INTEGER DEFAULT 0, note TEXT
);
CREATE TABLE IF NOT EXISTS xbrl_facts (
    cik INTEGER, entity TEXT, taxonomy TEXT, concept TEXT, label TEXT,
    unit TEXT, period_start TEXT, period_end TEXT, value REAL,
    fy INTEGER, fp TEXT, form TEXT, filed TEXT, accession TEXT, frame TEXT
);
CREATE INDEX IF NOT EXISTS ix_facts ON xbrl_facts(cik, concept, period_end);
CREATE TABLE IF NOT EXISTS filings (
    cik INTEGER, entity TEXT, accession TEXT, form TEXT, filing_date TEXT,
    report_date TEXT, primary_document TEXT, description TEXT, items TEXT,
    url TEXT, PRIMARY KEY (cik, accession)
);
CREATE TABLE IF NOT EXISTS note_figures (
    id INTEGER PRIMARY KEY,
    note_file TEXT, line_no INTEGER, source_keys TEXT, key_basis TEXT,
    number_text TEXT, value REAL, decimals INTEGER, unit TEXT,
    row_kind TEXT, row_text TEXT,
    status TEXT, match_kind TEXT, matched_url TEXT, matched_number TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS document_pages (
    url TEXT, page INTEGER, start INTEGER, end_at INTEGER, folio TEXT, PRIMARY KEY (url, page)
);
CREATE TABLE IF NOT EXISTS xbrl_claims (
    claim_id TEXT PRIMARY KEY, note_file TEXT, description TEXT, cik INTEGER,
    concepts TEXT, period_start TEXT, period_end TEXT, expected REAL,
    scale REAL, tolerance REAL, status TEXT, found_value REAL,
    found_concept TEXT, found_form TEXT, found_filed TEXT, detail TEXT
);
""".replace("{FETCHES}", FETCHES)

# Columns added to a table after a workspace may have made it, as (table, column). `connect` adds any that's missing.
ADDED_COLUMNS = (("note_figures", "detail"),)
# A web address as a note writes it. It ends at a space or a closing mark, but keeps parentheses it opens and closes, as
# in https://en.wikipedia.org/wiki/Northbridge_(company), so one written inside parentheses or a Markdown link still ends
# before the parenthesis that closes them.
URL = re.compile(r"https?://(?:[^\s()>\"`\]]|\([^\s()>\"`\]]*\)|\()+")
# A file with no public address, such as a PDF from a data room or an email, named in a Sources entry as `file:deck.pdf`.
# Its bytes come from `drillcore import-file`, never from a fetch.
LOCAL = "file:"
FILE_ADDRESS = re.compile(r"(?<![\w/.:])file:[^\s)>\"`\]]+")
KEY_LINE = re.compile(r"^\s*-\s+\*{0,2}([A-Z]{1,2}\d{1,3}[a-z]?)\.\*{0,2}\s")
KEY_TOKEN = re.compile(r"(?<![\w.\-/])([A-Z]{1,2}\d{1,3}[a-z]?)(?![\w\-])")
# A Markdown link, its address in the brackets: `[a paper](https://...)`.
MARKDOWN_LINK = re.compile(r"\[[^\]\n]*\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)")
# Brackets that open with a key, as a citation is written: "(S1)", "(S1, S2)", "(S1 p. 4)".
BRACKETED = re.compile(r"\(\s*[A-Z]{1,2}\d{1,3}[a-z]?(?![\w\-])[^()\n]*\)")
SEC_FOLDER = re.compile(r"https://www\.sec\.gov/Archives/edgar/data/\d+/\d+/")
R_TOKEN = re.compile(r"(?<![\w])R(\d{1,3})(?:\.htm)?(?![\w])")
# A number not glued to a preceding ASCII letter or digit, so "S11", "Q3" and "F3300" are skipped, but allowed to
# carry a unit after it, as in "16.0B".
NUMBER = re.compile(r"(?<![A-Za-z0-9_.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![0-9]|[.,][0-9])")
# In a source a currency code can touch the number, as in "RMB107.49", so only a digit or separator before it rules a
# match out there.
DOC_NUMBER = re.compile(r"(?<![0-9.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![0-9]|[.,][0-9])")
UNIT = re.compile(r"^\s?(%|bn\b|billion\b|million\b|thousand\b|M\b|B\b|k\b|cents?\b|¢)")
# A figure in cents, "62 cents" or "62¢": a source may write it so, or in whole units, as "$0.62".
CENTS = ("cent", "cents", "¢")
# A currency sign or code just before a number, as in "$0.30" or "USD 125", and a percentage's words just after it.
MONEY_BEFORE = re.compile(rf"{measures.MONEY}\s?$")
PER_CENT = re.compile(r"\s?(?i:per\s?cent|percent|pct)\b")
# How a text writes a number, for matching a figure in cents: in cents ("62 cents", "62¢"), bare (no currency sign or
# unit of its own, so that its unit, if any, is stated elsewhere), or otherwise ("$62", "62M", "62%"). A figure in cents
# is matched only as a figure in cents, or a bare one, and a figure in whole units only as one written otherwise, or
# a bare one: 62 cents is no $62.
IN_CENTS, BARE, OTHERWISE = "cents", "bare", "otherwise"
ANY_FORM = frozenset({IN_CENTS, BARE, OTHERWISE})


def written_as(text: str, start: int, end: int) -> str:
    """How a text writes the number at text[start:end]: `IN_CENTS`, `BARE` or `OTHERWISE`."""
    unit = UNIT.match(text[end:end + 10])
    if unit and unit.group(1) in CENTS:
        return IN_CENTS
    if unit or PER_CENT.match(text, end) or MONEY_BEFORE.search(text, max(0, start - 6), start):
        return OTHERWISE
    return BARE
CJK = re.compile(r"[一-鿿]")
# The columns checks/xbrl_claims.csv must have.
CLAIM_COLUMNS = ("claim_id", "note_file", "description", "cik", "concepts", "period_start", "period_end", "expected", "scale",
                 "tolerance")
# Rows that say their figures were worked out rather than read from a source. They aren't looked for in one.
WORKED_OUT = ("COMPUTED", "INFERENCE", "derived", "Derived", "Arithmetic", "arithmetic", "implied", "Implied")
# Rows that say their figures are the notes' own measurements, as a count of commits or a test's results: MEASURED or
# OWN, in capitals and written as a tag, on the row, its heading or the lead-in straight above it. A tag is the word in
# brackets of its own, "(MEASURED)"; a heading, list item or lead-in that opens with it, as "COMPUTED from the table
# above:" opens, "MEASURED from the logs:" or "## OWN"; or a table cell that is the word alone, but for the first, which
# is the row's label. "## WHAT THE SURVEY MEASURED" and "## OWN RESULTS" are headings in capitals, and say nothing of
# where a figure comes from.
OWN_TAG = r"(?:MEASURED|OWN)"
OWN_MEASURE = re.compile(rf"\(\s*{OWN_TAG}\s*\)|^(?:#+\s*|[-*+]\s+)?{OWN_TAG}(?=\s*(?::|$)|\s+[a-z])"
                         rf"|^\|(?:[^|]*\|)+?\s*{OWN_TAG}\s*(?=\|)")
# A code repository's page, or one of its changes: what a row about the notes' own runs links to name what it measured.
CODE_HOST = re.compile(r"^https?://(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|git\.sr\.ht|"
                       r"sourceforge\.net)/|/(?:pull|pulls|merge_requests|commit|commits|compare)/", re.I)
# What a marker can't stand in: code, and a quotation, someone else's words.
MARKER_HIDDEN = re.compile(r"`[^`]*`|\"[^\"\n]*\"|“[^”\n]*”")
# A note's list of sources, under a heading that may carry a number, as "## 5. Sources", and may call it References,
# a Bibliography or Works cited.
SOURCES_WORDS = r"(?:\d+(?:\.\d+)*\.?\s+)?(?:Sources|References|Bibliography|Works cited)\b"
SOURCES_HEADING = re.compile(rf"^#+\s*{SOURCES_WORDS}", re.I)
NOT_NOTES = re.compile(rf"^#+\s*(?:{SOURCES_WORDS}|Gaps and cautions)", re.I)
# Where a source's text breaks a line, however it writes the break. Python's own line splitting breaks at all of these,
# so each becomes a plain newline, and a line break is always one a reader sees.
LINE_BREAK = re.compile("\r\n?|[\v\f\x1c-\x1e\x85  ]")
# What a reader never sees in a source's text, but a terminal acts on or a reader's eye is misled by: control characters
# (an escape sequence can clear a screen, rewrite a line or set a clipboard), direction overrides and isolates, which
# show text in an order other than the one it's stored in, and invisible joiners and marks.
UNSEEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f؜​‎‏‪-‮⁠-⁤⁦-⁩﻿]")
# Encodings a page may name but a browser doesn't read it in. Each turns plain-looking bytes into other characters, so
# what this tool would read isn't what the page shows: UTF-7 makes `+ADw-` a `<`, and the escape codecs make `\x1b` an
# escape character.
UNREAD_ENCODINGS = frozenset({"utf-7", "unicode-escape", "raw-unicode-escape", "punycode", "idna"})
# An inline style that hides an element, and every element inside it, from a reader.
HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)"
                          r"|opacity\s*:\s*(?:0+(?:\.0*)?|\.0+)%?)\s*(?:!\s*important\s*)?(?:;|$)", re.I)


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(ws: Workspace) -> sqlite3.Connection:
    """The workspace's database, made if it isn't there, with the tables this module keeps."""
    (ws.data / "raw").mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ws.database_path)
    con.executescript(SCHEMA)
    for table, column in ADDED_COLUMNS:
        if column not in {row[1] for row in con.execute(f"PRAGMA table_info({table})")}:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    narrow_fetches(con)
    return con


def narrow_fetches(con: sqlite3.Connection) -> None:
    """Bring a `fetches` table with more columns than its nine back to them. A build between releases kept a failure's
    kind and since when on `fetches` itself, as `error_kind` and `failed_since`, and there a nine-value insert, as an
    older version or Pyrite's mirror writes a fetch, fails. Each kind they recorded is kept in `fetch_failures`, for the
    fetch it was recorded with, and the table is made again with its nine columns and every row."""
    columns = [row[1] for row in con.execute("PRAGMA table_info(fetches)")]
    extra = set(columns) - set(FETCH_COLUMNS)
    # Only those two are taken out: a column of any other making is left alone, with what it holds.
    if not extra or not extra <= {"error_kind", "failed_since"} or not set(FETCH_COLUMNS) <= set(columns):
        return
    con.execute("BEGIN IMMEDIATE")
    try:
        if extra == {"error_kind", "failed_since"}:
            con.execute("INSERT OR REPLACE INTO fetch_failures(url, kind, since, fetched_at) SELECT url, error_kind,"
                        " COALESCE(failed_since, fetched_at), fetched_at FROM fetches WHERE error_kind IS NOT NULL")
        elif "error_kind" in extra:
            con.execute("INSERT OR REPLACE INTO fetch_failures(url, kind, since, fetched_at) SELECT url, error_kind,"
                        " fetched_at, fetched_at FROM fetches WHERE error_kind IS NOT NULL")
        con.execute("DROP TABLE IF EXISTS fetches_nine")
        con.execute(FETCHES.replace("fetches (", "fetches_nine (", 1))
        con.execute("INSERT INTO fetches_nine(url, final_url, http_status, content_type, bytes, sha256, raw_path, fetched_at, error)"
                    " SELECT url, final_url, http_status, content_type, bytes, sha256, raw_path, fetched_at, error FROM fetches")
        con.execute("DROP TABLE fetches")
        con.execute("ALTER TABLE fetches_nine RENAME TO fetches")
        con.commit()
    except BaseException:
        con.rollback()
        raise


def clean_url(url: str) -> str:
    """A URL as it's fetched: no trailing punctuation or fragment, and the SEC's viewer address read as the file's."""
    url = url.rstrip(".,;:*").split("#")[0]
    url = url.replace("https://www.sec.gov/ix?doc=/", "https://www.sec.gov/")
    return url.replace("https://prodmod.sec.gov/", "https://www.sec.gov/")


# ---------------------------------------------------------------- the notes

def notes_folder(ws: Workspace) -> Path:
    """Where the workspace keeps its notes: `[notes] folder` in its settings, or research/."""
    return ws.root / ws.config().get("notes", {}).get("folder", "research")


def note_files(ws: Workspace) -> list[Path]:
    """The workspace's notes: every Markdown file in its notes folder, apart from any its settings say to skip."""
    folder = notes_folder(ws)
    skip = set(ws.config().get("notes", {}).get("skip", []))
    return sorted(p for p in folder.glob("*.md") if p.name not in skip) if folder.is_dir() else []


def note_body(path: Path) -> Iterator[tuple[int, str]]:
    """A note's body, as (line number, the line stripped): its headings, rows, bullets and prose, but no blank lines
    and nothing under a Sources or a Gaps and cautions heading. This is where a note cites its sources by key."""
    in_sources = False
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        row = line.strip()
        if row.startswith("#"):
            in_sources = bool(NOT_NOTES.match(row))
        if row and not in_sources:
            yield line_no, row


def source_entries(text: str) -> list[tuple[int, str]]:
    """A note's Sources entries, as (line number, key): each line written `- **S1.** ...` under a Sources heading
    (`SOURCES_HEADING`), or elsewhere when it writes its address bare, as `- S7. The filing: https://...`. A line written
    so with no address, or one only in a link, as "- **F1.** The first rule" or "- R1a. A repeat ([paper](https://...))",
    is a labelled point and no source: a label names no address of its own, and isn't read as a key unless a Sources
    list defines it."""
    return [(line_no, key) for line_no, key, _ in placed_entries(text)]


def placed_entries(text: str) -> list[tuple[int, str, bool]]:
    """A note's Sources entries (`source_entries`), each with whether it stands under a Sources heading."""
    found: list[tuple[int, str, bool]] = []
    listing = False
    for line_no, line in enumerate(text.splitlines(), 1):
        row = line.strip()
        if row.startswith("#"):
            listing = bool(SOURCES_HEADING.match(row))
            continue
        listed = KEY_LINE.match(line)
        if listed and (listing or bare_address(line)):
            found.append((line_no, listed.group(1), listing))
    return found


def bare_address(line: str) -> bool:
    """Whether a line writes an address bare, not as the target of a Markdown link: `https://...` or `file:...`, but
    not `[a paper](https://...)`."""
    return bool(FILE_ADDRESS.search(line)) or any(not line[:found.start()].endswith("](") for found in URL.finditer(line))


def cells(row: str) -> list[str]:
    """A table row's cells, each without the blanks around it."""
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def table_headers(text: str) -> dict[int, list[str]]:
    """For each table row in a note's text, by line number, the cells of its table's header."""
    lines = text.splitlines()
    headers: dict[int, list[str]] = {}
    header: list[str] = []
    for number, line in enumerate(lines, 1):
        row = line.strip()
        if not row.startswith("|"):
            header = []
            continue
        if number < len(lines) and re.fullmatch(r"\|[\s\-:|]+\|", lines[number].strip()):
            header = cells(row)
        headers[number] = header
    return headers


def address_spans(line: str) -> list[tuple[int, int, str]]:
    """Each address a line writes, web or local, as (start, end, the address as it's fetched), in order."""
    web = [(m.start(), m.end(), clean_url(m.group(0))) for m in URL.finditer(line)]
    # A `file:` inside a web address, as in ?doc=file:annual.pdf, is part of that address, not a local file.
    local = [(m.start(), m.end(), clean_url(m.group(0))) for m in FILE_ADDRESS.finditer(line)
             if not any(start <= m.start() < end for start, end, _ in web)]
    return sorted(web + local)


def cited_on(text: str, known: Container[str]) -> list[str]:
    """What a line, heading or paragraph cites, in order: each source key it writes that the note can use, then each
    address it writes, in a link or bare, that the notes cite (`keys_by_note` gives each such address as a key of its
    own). A link cites the page it names just as a key does."""
    keys, links = cited_parts(text, known)
    return list(dict.fromkeys(keys + links))


def cited_parts(text: str, known: Container[str]) -> tuple[list[str], list[str]]:
    """What a line cites (`cited_on`), as the keys it writes and the addresses it writes, apart."""
    keys = list(dict.fromkeys(key for key in KEY_TOKEN.findall(text) if key in known))
    links = list(dict.fromkeys(url for _, _, url in address_spans(text) if url in known))
    return keys, links


def own_marked(text: str) -> bool:
    """Whether a line marks figures as the notes' own measurements (`OWN_MEASURE`), outside its links, addresses, code
    and quotations: "Our runs (MEASURED)", not "[pull 17](https://.../17?view=(OWN))"."""
    blank = " "
    hidden = MARKER_HIDDEN.sub(blank, URL.sub(blank, MARKDOWN_LINK.sub(blank, text.strip())))
    return bool(OWN_MEASURE.search(hidden))


def subject_link(row: str) -> str:
    """The address a table row's first cell is, whole: `| [scanner](https://...) | 412 |` or `| https://... | 412 |`,
    or "" for none. Such a link names what the row is about, as a label does."""
    if not row.startswith("|"):
        return ""
    first = cells(row)[0]
    linked = MARKDOWN_LINK.fullmatch(first)
    spans = address_spans(linked.group(1) if linked else first)
    return spans[0][2] if len(spans) == 1 and (linked or (spans[0][0], spans[0][1]) == (0, len(first))) else ""


def unsourcing_subject(row: str, known: Container[str], marked: bool = False) -> str:
    """The address a table row's first cell is (`subject_link`), when the row writes it nowhere else and the notes cite
    it, and it's a code host's page (`CODE_HOST`) or the row is `marked` as the notes' own measurements: in a note with
    no Sources list, it names what the row is about, and cites the row's figures by itself no more than a label does.
    A paper's link in a literature table cites the row. "" for none."""
    subject = subject_link(row)
    if not subject or subject not in known or sum(url == subject for _, _, url in address_spans(row)) > 1:
        return ""
    return subject if marked or CODE_HOST.search(subject) else ""


def cites_itself(own_keys: list[str], links: list[str]) -> bool:
    """Whether a line cites a source of its own: a key, or a link to anything but a code host's page, which on a row of
    the notes' own measurements names what was measured. Such a line is judged, whatever marks it as the notes' own."""
    return bool(own_keys) or any(not CODE_HOST.search(link) for link in links)


def by_keys(known: Mapping[str, list[str]]) -> bool:
    """Whether a note has a Sources list to cite from, its own or the one it borrows: a key, not an address standing
    for itself, with an address behind it."""
    return any(urls and not (URL.match(key) or key.startswith(LOCAL)) for key, urls in known.items())


def binding(own_keys: list[str], own_links: list[str], section: list[str]) -> tuple[list[str], str]:
    """The keys a row cites, and whether from the row or its section, given the keys and links it writes and those its
    heading and lead-in give. A key written on the row replaces the section's; a link only adds to them, since a row
    links a page in passing (a definition, a glossary) as often as to cite it."""
    if own_keys:
        return list(dict.fromkeys(own_keys + own_links)), "row"
    if own_links:
        return list(dict.fromkeys(section + own_links)), "row"
    return section, "section"


def record_sources(ws: Workspace, con: sqlite3.Connection) -> int:
    """Record every URL the notes cite. Returns the number of distinct URLs known afterwards."""
    con.execute("DELETE FROM sources WHERE origin IN ('cited', 'r_page')")
    insert = ("INSERT OR IGNORE INTO sources(note_file, source_key, url, origin, line_no, citation)"
              " VALUES (?,?,?,?,?,?)")
    for path in note_files(ws):
        # The Sources entry a line goes on with, as (its key, its line number, its indent): a line indented past an entry's
        # bullet, as "  Archived copy: https://..." under "- **S2.** ...", is part of it, and gives its key an address.
        entry: tuple[str, int, int] | None = None
        entries = dict(source_entries(path.read_text(encoding="utf-8")))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            listed = KEY_LINE.match(line) if number in entries else None
            indent = len(line) - len(line.lstrip())
            if listed:
                entry = (listed.group(1), number, indent)
            elif line.strip() and (entry is None or indent <= entry[2]):
                entry = None
            spans = address_spans(line)
            if not spans:
                continue
            key, at = (entry[0], entry[1]) if entry else (None, number)
            citation = line.strip()[:1200]
            for _, _, url in spans:
                if not url.endswith("..."):
                    con.execute(insert, (path.name, key, url, "cited", at, citation))
            # A filing's XBRL note pages, written as "R18" or ".../R18.htm" after the filing's address.
            bases = [(m.start(), m.group(0)) for m in SEC_FOLDER.finditer(line)]
            if not (key and bases):
                continue
            for page in R_TOKEN.finditer(line):
                if any(start <= page.start() < end for start, end, _ in spans):
                    continue
                before = [base for position, base in bases if position < page.start()]
                base = before[-1] if before else bases[0][1]
                con.execute(insert, (path.name, key, f"{base}R{page.group(1)}.htm", "r_page", at, citation))
    con.commit()
    return int(con.execute("SELECT COUNT(DISTINCT url) FROM sources").fetchone()[0])


# ---------------------------------------------------------------- fetching

_last_hit: dict[str, float] = {}


def polite_wait(url: str) -> None:
    """Leave a gap between requests to one host."""
    host = urllib.parse.urlparse(url).netloc
    gap = 0.35 if host.endswith("sec.gov") else 1.5
    wait = _last_hit.get(host, 0) + gap - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.time()


def public_host(host: str) -> bool:
    """Whether every address a host name stands for is on the public internet: not this machine, not a private
    network, not a cloud's metadata service. A name that doesn't resolve is left for the fetch to fail on."""
    try:
        found = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return True
    try:
        return all(ipaddress.ip_address(str(info[4][0]).split("%")[0]).is_global for info in found)
    except ValueError:
        return False


class Redirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to another public web address, with the same pause before it as any request to its host.

    The address a note cites is the note's choice. Where it redirects is the site's, so a page can't send the fetch to a
    file transfer, to this machine, or into the network it runs on, and have what it finds there kept as the source."""

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> urllib.request.Request | None:
        target = urllib.parse.urlparse(newurl)
        refusal = ("a redirect to something other than a web address" if target.scheme not in ("http", "https")
                   else "a redirect to an address that isn't on the public internet" if not public_host(target.hostname or "")
                   else "a redirect to a name kept for examples" if reserved(newurl)
                   else None)
        if refusal:
            fp.close()
            raise urllib.error.URLError(f"refused {refusal}: {newurl[:200]}")
        polite_wait(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# Opens a web address. Its redirects are checked by `Redirects`.
OPENER = urllib.request.build_opener(Redirects)


# Names kept for examples and documentation (RFC 2606, RFC 6761). Nothing is at them, so they're never asked for.
RESERVED_DOMAINS = ("example.com", "example.net", "example.org")
RESERVED_SUFFIXES = ("example", "test", "invalid", "localhost")
# How a fetch's error starts when its address was one of those, so what reads it later knows it wasn't tried.
RESERVED_SAID = "reserved for examples, so never fetched"


def reserved(url: str) -> bool:
    """Whether an address is on a name kept for examples and documentation, where nothing is to be fetched."""
    host = urllib.parse.urlparse(url).hostname or ""
    try:
        # As the resolver will read it: a full-width "ｅｘａｍｐｌｅ.ｃｏｍ" or an ideographic full stop is example.com.
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    host = host.rstrip(".").lower()
    return (any(host == domain or host.endswith("." + domain) for domain in RESERVED_DOMAINS)
            or host.rsplit(".", 1)[-1] in RESERVED_SUFFIXES)


def http_get(url: str) -> Response:
    """Fetch one web address. Anything but http and https is refused, so a note can't name a local file, and a redirect
    is followed only to another public web address. An address on a name kept for examples isn't sent anywhere."""
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        return None, "", url, b"", "not a web address"
    if reserved(url):
        return None, "", url, b"", f"{RESERVED_SAID}: load its text with `{identity.SLUG} import-text`"
    polite_wait(url)
    # The scheme was checked just above, and each redirect is checked by `Redirects`, so this can't open a local file.
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})  # noqa: S310
    try:
        with OPENER.open(request, timeout=TIMEOUT) as response:
            body = response.read(MAX_BYTES)
            return response.status, response.headers.get("Content-Type", ""), response.geturl(), body, None
    except urllib.error.HTTPError as refused:
        return refused.code, refused.headers.get("Content-Type", "") if refused.headers else "", url, b"", f"HTTP {refused.code}"
    except (OSError, ValueError) as failed:  # timeouts, DNS, TLS, resets, a malformed address
        missing = NO_SUCH_HOST if no_such_host(failed) and host_missing(url) else ""
        return None, "", url, b"", f"{missing}{type(failed).__name__}: {failed}"


# ---------------------------------------------------------------- what a failed fetch came to

# Answers that say nothing is at an address.
GONE = (404, 410)
# How a failed fetch's error starts when the name server said the host doesn't exist, as against a lookup that failed
# for now, which says nothing about the host.
NO_SUCH_HOST = "no such host: "
# The kinds of failure that say an address is dead, once a later fetch confirms it (`confirmed_dead`).
DEAD = ("gone", "no_such_host")
# How long after an address first failed so a fetch must fail the same way to confirm it. A page can be missing for a
# moment while a site is rebuilt, and a name server can be wrong for one.
CONFIRM_AFTER = timedelta(hours=1)


def no_such_host(failed: BaseException) -> bool:
    """Whether a fetch failed because a name server said a host doesn't exist. A lookup that failed for now, or any
    other failure, isn't that. Which host it was, the address's own, a redirect's or a proxy's, is `host_missing`'s
    question."""
    reason = getattr(failed, "reason", failed)
    nonexistent = getattr(socket, "EAI_NONAME", None)
    return isinstance(reason, socket.gaierror) and nonexistent is not None and reason.errno == nonexistent


# How long a lookup of a host name may take, in seconds, before it's taken to have told nothing.
LOOKUP_TIMEOUT = 5.0


def lookup(host: str, timeout: float | None = None) -> bool | None:
    """Whether a host name resolves: True when it does, False when the name server says it doesn't exist, and None when
    the lookup failed some other way or took longer than `timeout` seconds (`LOOKUP_TIMEOUT`). The system's resolver
    takes no timeout, so the lookup runs on a thread of its own, and one that hangs is left to end by itself. Only the
    name is looked up; nothing is fetched."""
    answer: list[bool | None] = []
    nonexistent = getattr(socket, "EAI_NONAME", None)

    def ask() -> None:
        try:
            socket.getaddrinfo(host, None)
            answer.append(True)
        except socket.gaierror as failed:
            answer.append(False if nonexistent is not None and failed.errno == nonexistent else None)
        except (OSError, UnicodeError, ValueError):
            answer.append(None)

    asking = threading.Thread(target=ask, name=f"lookup {host}", daemon=True)
    asking.start()
    asking.join(LOOKUP_TIMEOUT if timeout is None else timeout)
    return answer[0] if answer else None


def opener_proxies() -> dict[str, str]:
    """The proxies `OPENER` was made with, by scheme, as the system named them then."""
    found: dict[str, str] = {}
    for handler in getattr(OPENER, "handlers", []):
        if isinstance(handler, urllib.request.ProxyHandler):
            found.update(getattr(handler, "proxies", {}))
    return found


def proxied(url: str) -> bool:
    """Whether a fetch of a web address goes through a proxy, as the system names one for its scheme, now or when this
    started. Through a proxy, a name that doesn't resolve may be the proxy's own, as off the network it serves."""
    parts = urllib.parse.urlparse(url)
    proxies = {**opener_proxies(), **urllib.request.getproxies()}
    if not any(proxies.get(scheme) for scheme in (parts.scheme, "all")):
        return False
    return not urllib.request.proxy_bypass(parts.hostname or "")


def host_missing(url: str) -> bool:
    """Whether an address's own host doesn't exist, now that a fetch of it failed for a name that didn't resolve. That
    name may be a redirect's or a proxy's, or the name server may have failed for a moment, so only a lookup of the
    address's host by itself saying it doesn't exist will do. Never through a proxy, whose name may be the one missing,
    and where a lookup of the host from here says nothing of what the proxy would find."""
    host = urllib.parse.urlparse(url).hostname
    return bool(host) and not proxied(url) and lookup(host or "") is False


def failure_kind(status: int | None, error: str | None) -> str:
    """What a failed fetch came to: "gone" for a 404 or 410, "refused" when the site refused the client (`REFUSED`),
    "no_such_host" when `http_get` was told the host doesn't exist, and "failed" for anything else, such as a timeout,
    a server error, a lookup that failed for now or an empty body."""
    if status in GONE:
        return "gone"
    if status in REFUSED:
        return "refused"
    if status is None and (error or "").startswith(NO_SUCH_HOST):
        return "no_such_host"
    return "failed"


# How many hosts `dns_works` looks up before it takes names not to resolve.
HOSTS_ASKED = 3


def dns_works(con: sqlite3.Connection, host: str, answered: frozenset[str] | set[str] = frozenset(),
              look: bool = True) -> bool:
    """Whether host names resolve at all just now, for a fetch that found `host` missing. Offline, some systems answer
    every lookup as though the name didn't exist, so a host is taken to be missing only while this holds. It holds when
    another host has answered a fetch this run (`answered`), or, with `look`, when another host the notes cite resolves:
    first those fetched before, then the rest in the order the notes cite them, up to `HOSTS_ASKED`, each lookup given
    `LOOKUP_TIMEOUT`. Only names are looked up; nothing is fetched."""
    if any(other != host for other in answered):
        return True
    if not look:
        return False
    hosts = [urllib.parse.urlparse(url).hostname for (url,) in con.execute(
        "SELECT url FROM fetches WHERE http_status = 200 AND url LIKE 'http%' ORDER BY fetched_at DESC")]
    hosts += [urllib.parse.urlparse(url).hostname for (url,) in con.execute(
        "SELECT url FROM sources WHERE url LIKE 'http%' ORDER BY id")]
    others = [other for other in dict.fromkeys(hosts) if other and other != host]
    return any(lookup(other) for other in others[:HOSTS_ASKED])


def failure(con: sqlite3.Connection, url: str) -> tuple[str | None, str | None, str | None]:
    """What an address's last fetch came to, as (its kind, since when the address has failed so, when it was made). The
    kind is None for a fetch that worked, or failed in a way this version didn't record: one an older version recorded,
    which says only its status, gives a 404 or 410 as "gone" and a refusal as "refused", seen first when it was made."""
    row = con.execute("SELECT f.http_status, f.error, f.fetched_at, x.kind, x.since FROM fetches f LEFT JOIN fetch_failures x"
                      " ON x.url = f.url AND x.fetched_at = f.fetched_at WHERE f.url=?", (url,)).fetchone()
    if row is None:
        return None, None, None
    status, error, at, kind, since = row
    if kind is None and (status in GONE or status in REFUSED):
        kind, since = failure_kind(status, error), at
    return kind, since, at


def failing_since(con: sqlite3.Connection, url: str, kind: str, at: str) -> str:
    """Since when an address has failed as `kind`, now that a fetch at `at` failed so: since the first of an unbroken
    run of failures of that kind, or `at` (`failure`)."""
    before, since, _ = failure(con, url)
    return since or at if before == kind else at


def moment(at: str | None) -> datetime | None:
    """A time as the database writes it, or None when it can't be read."""
    try:
        return datetime.strptime(at or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def confirmed_dead(kind: str | None, since: str | None, at: str | None) -> bool:
    """Whether a failure says its address is dead: a 404 or 410, or no such host, answered again by a fetch at least
    `CONFIRM_AFTER` after the first. Anything less, a failure of unknown kind included, says nothing."""
    first, last = moment(since), moment(at)
    return kind in DEAD and first is not None and last is not None and last - first >= CONFIRM_AFTER


def confirm_by(since: str | None, at: str | None) -> str:
    """When a fetch that fails the same way would confirm a failure first seen at `since` (or `at`)."""
    first = moment(since) or moment(at)
    return (first + CONFIRM_AFTER).strftime("%Y-%m-%dT%H:%M:%SZ") if first else "an hour from now"


def guess_ext(content_type: str, body: bytes) -> str:
    kind = content_type.lower()
    if body[:5] == b"%PDF-" or "pdf" in kind:
        return ".pdf"
    if "json" in kind:
        return ".json"
    if "csv" in kind:
        return ".csv"
    if "html" in kind or body[:200].lstrip().lower().startswith((b"<!doctype", b"<html")):
        return ".html"
    if "xml" in kind:
        return ".xml"
    return ".txt" if kind.startswith("text/") else ".bin"


def save_raw(ws: Workspace, body: bytes, ext: str, sub: str = "raw") -> tuple[str, str]:
    """Keep a fetched body under the workspace's data folder, named by its hash. Returns the hash and the path from
    the workspace's root."""
    digest = hashlib.sha256(body).hexdigest()
    relative = Path("data") / sub / f"{digest[:20]}{ext}"
    full = ws.root / relative
    full.parent.mkdir(parents=True, exist_ok=True)
    if not full.exists():
        full.write_bytes(body)
    return digest, relative.as_posix()


def hides(attrs: list[tuple[str, str | None]]) -> bool:
    """Whether an element's own attributes hide it from a reader: the `hidden` attribute, or an inline style that
    doesn't display it, makes it invisible or makes it fully transparent. `hidden="until-found"` is shown when a reader
    searches the page, so it's read."""
    for name, value in attrs:
        if name == "hidden" and (value or "").strip().lower() != "until-found":
            return True
        if name == "style" and value and HIDDEN_STYLE.search(value):
            return True
    return False


class TextExtractor(HTMLParser):
    """A page's text as a reader sees it, with table cells kept apart. Scripts and styles are left out, and so is every
    element the page hides with an attribute or an inline style, with everything inside it: a page can't hold a figure
    or a quotation its reader never sees and have it count as what the page says. A style sheet's rules aren't read,
    so text a class hides is still read."""
    BLOCK = frozenset({"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul",
                       "ol", "dd", "dt", "pre", "blockquote", "hr", "tr"})
    SKIP = frozenset({"script", "style", "noscript", "svg", "template"})
    # Elements that never hold anything, so never wait for an end tag.
    VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                      "track", "wbr"})
    # Elements whose end tag a page may leave out: a new one of these, or of its kin, ends the one open.
    ENDS_SAME = {"p": {"p"}, "li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "tr": {"tr", "td", "th"},
                 "td": {"td", "th"}, "th": {"td", "th"}, "option": {"option"}}
    # What starts a block, and so ends a paragraph left open.
    ENDS_PARAGRAPH = frozenset({"address", "article", "aside", "blockquote", "div", "dl", "fieldset", "footer", "form",
                                "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "menu", "nav", "ol", "p", "pre",
                                "section", "table", "ul"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.title: list[str] = []
        self.skipping = 0
        self.in_title = False
        # The elements open now, innermost last, each with whether it hides what's in it; how many of each tag are
        # open, so an end tag for one that isn't is passed over at once; and how many open elements hide.
        self.open: list[tuple[str, bool]] = []
        self.open_count: dict[str, int] = {}
        self.hiding = 0

    def _push(self, tag: str, hidden: bool) -> None:
        self.open.append((tag, hidden))
        self.open_count[tag] = self.open_count.get(tag, 0) + 1
        self.hiding += hidden

    def _pop(self) -> None:
        tag, hidden = self.open.pop()
        self.open_count[tag] -= 1
        self.hiding -= hidden

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.in_title = self.in_title or tag == "title"
        if tag in self.SKIP:
            self.skipping += 1
        if tag not in self.VOID:
            ends = self.ENDS_SAME.get(tag, set())
            while self.open and (self.open[-1][0] in ends or (tag in self.ENDS_PARAGRAPH and self.open[-1][0] == "p")):
                self._pop()
            self._push(tag, hides(attrs))
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP and self.skipping:
            self.skipping -= 1
        shown = not self.hiding
        if self.open_count.get(tag):
            while self.open[-1][0] != tag:
                self._pop()
            self._pop()
        if tag in ("td", "th") and shown:
            self.out.append(" | ")
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
        elif not self.skipping and not self.hiding:
            self.out.append(data)


def readable_encoding(name: str) -> bool:
    """Whether a page's named encoding is one to read it in: a text encoding Python knows, and not one of
    `UNREAD_ENCODINGS`, which a browser doesn't read a page in."""
    try:
        found = codecs.lookup(name)
    except LookupError:
        return False
    return getattr(found, "_is_text_encoding", True) and found.name not in UNREAD_ENCODINGS


def decode_bytes(body: bytes, content_type: str) -> str:
    """A body as text, by the encoding its headers or its own first lines name, then UTF-8, then Windows-1252. A named
    encoding that `readable_encoding` turns down is passed over."""
    named = re.search(r"charset=([\w\-]+)", content_type or "", re.I)
    candidates = [named.group(1)] if named else []
    meta = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", body[:4000], re.I)
    if meta:
        candidates.append(meta.group(1).decode("ascii", "ignore"))
    for encoding in [*(name for name in candidates if readable_encoding(name)), "utf-8", "cp1252"]:
        try:
            return body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", "replace")


def unseen_removed(text: str) -> str:
    """Text with every line break made a newline and what `UNSEEN` matches taken out."""
    return UNSEEN.sub("", LINE_BREAK.sub("\n", text))


def shown(text: str) -> str:
    """Text from a source, or from anything else outside, made safe to print on one line: what a reader can't see is
    taken out, and line breaks and runs of blanks are one space. A terminal then shows it as text and acts on none of
    it."""
    return " ".join(unseen_removed(text).split())


def tidy(text: str) -> str:
    """A source's text as it's kept: what a reader can't see taken out, blanks evened out and empty lines dropped."""
    text = unseen_removed(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"( \| )+\n", "\n", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def email_text(body: bytes) -> tuple[str | None, str | None, str]:
    """A stored email's subject, and as its text its sender, date and subject lines over its plain body (or its HTML
    body's text when it has no plain one). Attachments aren't read."""
    message = email.message_from_bytes(body, policy=email.policy.default)
    assert isinstance(message, email.message.EmailMessage)
    head = [f"{name}: {message[name]}" for name in ("From", "To", "Date", "Subject") if message[name]]
    part = message.get_body(preferencelist=("plain", "html"))
    content = ""
    if isinstance(part, email.message.EmailMessage):
        try:
            content = str(part.get_content())
        except (LookupError, UnicodeError):
            # Mail clients write charsets Python doesn't know, such as unknown-8bit. Read the bytes as UTF-8 instead.
            raw = part.get_payload(decode=True)
            content = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
        if part.get_content_subtype() == "html":
            parser = TextExtractor()
            parser.feed(content)
            content = "".join(parser.out)
    subject = str(message["Subject"] or "")[:300] or None
    return subject, tidy("\n".join([*head, "", content])), "email"


# The ways this module reads text from a stored body itself, as the documents table records them. Any other is the method
# `import-text` was told the text was gathered by.
EXTRACTORS = ("html", "pdftotext", "text", "email", "json", "csv")
# The setting that has a JSON source read as text, as a message names it.
READ_JSON = "[sources] read_json"
JSON_NOT_LISTED = f"JSON, which is read as text only when the workspace lists its address under {READ_JSON}"
JSON_UNREADABLE = "not JSON that can be read"
# The mark some files start with to say how they're encoded. It isn't part of what the file says.
BOM = chr(0xFEFF)


class _Written(str):
    """A number in a JSON file, held as the characters the file writes it in."""
    __slots__ = ()


class _Members(list[tuple[str, Any]]):
    """A JSON object's members, in the file's order, as (name, value)."""
    __slots__ = ()


def _json_scalar(value: Any) -> str:
    return "true" if value is True else "false" if value is False else "null" if value is None else str(value)


def json_text(body: str) -> str | None:
    """A JSON file's values as lines of text, or None when it isn't JSON that can be read.

    Nothing is worked out and no value is changed. A number is written in the characters the file writes it in, long
    decimals and exponents included, never as Python would print it; a string is its own text; true, false and null are
    those words. Each line starts with where its values sit in the file, the names on the way down joined by dots:

        meta | symbol: NBR | currency: USD;
        prices | date: 2026-01-02 | close: 12.5;
        closes: 12.300000190734863;

    An object's plain values share one line, each after its own name, so a record stays together. Each plain value of
    a list has a line to itself. A place in a list has no number in the file, so none is written: text holds only
    figures the file holds. Every line ends with a semicolon, so a number ending one line is never read with a word
    starting the next, as "5" over a member named "million" would be."""
    try:
        data = json.loads(body.lstrip(BOM), parse_float=_Written, parse_int=_Written, parse_constant=_Written,
                          object_pairs_hook=_Members)
    except (ValueError, RecursionError):
        return None
    lines: list[str] = []
    todo: list[tuple[str, Any]] = [("", data)]
    while todo:
        path, node = todo.pop()
        if isinstance(node, list) and not node:
            lines.append((f"{path}: " if path else "") + ("{}" if isinstance(node, _Members) else "[]"))
        elif isinstance(node, _Members):
            cells = [f"{name}: {_json_scalar(value)}" for name, value in node if not isinstance(value, list)]
            if cells:
                lines.append(" | ".join([path, *cells] if path else cells))
            todo.extend(reversed([(f"{path}.{name}" if path else name, value) for name, value in node if isinstance(value, list)]))
        elif isinstance(node, list):
            todo.extend(reversed([(path, item) for item in node]))
        else:
            lines.append((f"{path}: " if path else "") + _json_scalar(node))
    return tidy("".join(f"{line};\n" for line in lines))


def csv_text(body: str) -> str:
    """A CSV file read as a table: each record a line, its cells joined by " | " as a table's are, so its heading row
    gives each column its period and label, and two figures in cells side by side ("551,572") are never read as one
    number. A cell is written as the file writes it, a thousands comma inside quotes kept; a bar inside a cell becomes a
    slash, so it can't split the cell. Commas, semicolons and tabs are each tried as what separates the cells."""
    body = body.lstrip(BOM)
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(body[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = csv.reader(io.StringIO(body), dialect)
    lines = [" | ".join(cell.strip().replace("|", "/") for cell in row) for row in rows if any(cell.strip() for cell in row)]
    return tidy("\n".join(lines))


def json_addresses(ws: Workspace) -> frozenset[str]:
    """The addresses whose JSON the workspace says to read as text: `[sources] read_json` in its settings, each a web
    address or a `file:` one, as a Sources entry writes it."""
    listed = ws.config().get("sources", {}).get("read_json", [])
    return frozenset(clean_url(str(address).strip()) for address in ([listed] if isinstance(listed, str) else listed))


@dataclass(frozen=True)
class Extracted:
    """What was read from a stored body: its title, its text (None when the kind isn't one this reads), how the text
    was read, and for a PDF, where each page starts and ends in the text and the number printed on it."""
    title: str | None
    text: str | None
    how: str
    pages: list[tuple[int, int, str]] | None = None


def extract(ws: Workspace, raw_path: str, ext: str, content_type: str, address: str = "") -> Extracted:
    """Read a stored body. A PDF's pages are read one by one, so a pinpoint such as `p.47` can be held to its page.

    `address` is the source's own, which decides whether a JSON body is read. A JSON address often stands for more than
    the file behind it: a note may give one address of a data service as the source of figures the service serves from
    many, and those are held by `claims`, against the structured facts. Read as text, that one file would be all its
    rows are judged by, and every figure from the others would fail. So JSON is read only when the workspace says the
    notes take their figures from that very file."""
    full = ws.root / raw_path
    if ext == ".pdf":
        program = shutil.which("pdftotext")
        if not program:
            return Extracted(None, None, "no pdftotext")
        try:
            done = subprocess.run([program, "-layout", "-enc", "UTF-8", str(full), "-"], capture_output=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as failed:
            return Extracted(None, None, f"pdftotext failed: {failed}")
        # pdftotext ends each page with a form feed.
        leaves = done.stdout.decode("utf-8", "replace").split("\f")
        if len(leaves) > 1 and not leaves[-1].strip():
            leaves.pop()
        text, spans = pages.joined([tidy(leaf) for leaf in leaves])
        return Extracted(None, text, "pdftotext", spans)
    body = full.read_bytes()
    if ext in (".html", ".xml"):
        parser = TextExtractor()
        parser.feed(decode_bytes(body, content_type))
        return Extracted(tidy(" ".join(parser.title))[:300] or None, tidy("".join(parser.out)), "html")
    if ext == ".csv" or (ext == ".txt" and "csv" in content_type.lower()):
        # A copy kept as plain text before CSV was read as a table is read as one by `fetch --reread`.
        return Extracted(None, csv_text(decode_bytes(body, content_type)), "csv")
    if ext == ".txt":
        return Extracted(None, tidy(decode_bytes(body, content_type)), "text")
    if ext == ".eml":
        return Extracted(*email_text(body))
    if ext == ".json":
        if address not in json_addresses(ws):
            return Extracted(None, None, JSON_NOT_LISTED)
        written = json_text(decode_bytes(body, content_type))
        return Extracted(None, None, JSON_UNREADABLE) if written is None else Extracted(None, written, "json")
    return Extracted(None, None, "not text")


def extract_text(ws: Workspace, raw_path: str, ext: str, content_type: str, address: str = "") -> tuple[str | None, str | None, str]:
    """A stored body's title, text and how the text was read. The text is None when the kind isn't one this reads."""
    read = extract(ws, raw_path, ext, content_type, address)
    return read.title, read.text, read.how


def keep_text(con: sqlite3.Connection, url: str, read: Extracted) -> None:
    """Store what was read from a document, with its pages."""
    assert read.text is not None
    con.execute("INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?)", (url, read.title, read.text, len(read.text), read.how))
    pages.record(con, url, read.pages)


def sec_archive(url: str) -> bool:
    """Whether an address is in the SEC's filing archive. Only an index there is read for the documents it lists: on
    any other host, an address that merely spells out "sec.gov/Archives" would choose what's added to a note's sources."""
    parts = urllib.parse.urlparse(url)
    return parts.scheme in ("http", "https") and parts.hostname == "www.sec.gov" and parts.path.startswith("/Archives/")


def filing_documents(index_html: str, index_url: str) -> list[str]:
    """The documents an EDGAR filing index page lists, apart from the index itself and the XBRL note pages."""
    folder = urllib.parse.urlparse(index_url.rsplit("/", 1)[0] + "/").path
    found: list[str] = []
    for href in re.findall(r'href="([^"]+)"', index_html):
        href = href.replace("/ix?doc=", "")
        name = href.rsplit("/", 1)[-1]
        if (href.startswith(folder) and name.lower().endswith((".htm", ".html")) and not name.endswith("-index.htm")
                and not re.fullmatch(r"R\d+\.htm", name) and f"https://www.sec.gov{href}" not in found):
            found.append(f"https://www.sec.gov{href}")
    return found[:12]


def fetch(ws: Workspace, con: sqlite3.Connection, retry_failed: bool = False,
          get: Callable[[str], Response] | None = None, say: Callable[[str], None] = print) -> dict[str, int]:
    """Download every recorded URL that hasn't been fetched, once each. A cited filing index also brings in the
    documents inside the filing. Returns how many were fetched, failed, refused and skipped because they're had, and
    when any were, how many were left because they failed before (`retry_failed` tries those again) or were refused
    before, and how many JSON sources were read from a copy already kept or had their text dropped (see `sync_json`).

    An address whose text is held, whether fetched or gathered by hand, is had, and isn't asked for again. Nor is one
    that refused this client: the refusal stands, and its text is for gathering by hand (`import_text`)."""
    get = get or http_get
    # Whether each address tried before was fetched: answered 200 with something to keep, as the count says below.
    done = {url: bool(kept) and not blocked(error) for url, kept, error in
            con.execute("SELECT url, http_status = 200 AND bytes > 0, error FROM fetches")}
    texts = {url for (url,) in con.execute("SELECT url FROM documents")}
    refused = {url for url, status, error in con.execute("SELECT url, http_status, error FROM fetches")
               if status in REFUSED or blocked(error)}
    made_up = {url for (url,) in con.execute("SELECT url FROM fetches WHERE error LIKE ?", (RESERVED_SAID + "%",))}
    queue = [row[0] for row in con.execute("SELECT DISTINCT url FROM sources ORDER BY id")]
    seen: set[str] = set()
    counts = {"ok": 0, "failed": 0, "skipped": 0}
    # Whether host names resolve at all: true once any host has answered, and looked up once a run, the first time a
    # host is said not to exist (`dns_works`).
    resolving: bool | None = None
    answered: set[str] = set()
    position = 0
    while position < len(queue):
        url = queue[position]
        position += 1
        if url in seen:
            continue
        seen.add(url)
        if url.startswith(LOCAL):
            # A local file has no address to fetch. Its bytes come from `import-file`.
            if not con.execute("SELECT 1 FROM local_files WHERE address=?", (url,)).fetchone():
                counts["local"] = counts.get("local", 0) + 1
                keys = ", ".join(sorted({key for (key,) in con.execute(
                    "SELECT source_key FROM sources WHERE url=? AND source_key IS NOT NULL", (url,))})) or "KEY"
                say(f"local   {url[:110]} (a file, not a web address: run `{identity.SLUG} import-file PATH --key {keys}`)")
            continue
        had = done.get(url, False) or url in texts
        if had or (url in done and (url in refused or url in made_up or not retry_failed)):
            left = ("skipped" if had else "refused_earlier" if url in refused else "reserved_earlier" if url in made_up
                    else "failed_earlier")
            counts[left] = counts.get(left, 0) + 1
            continue
        status, content_type, final, body, error = get(url)
        host = urllib.parse.urlparse(url).hostname or ""
        if status is not None:
            answered.add(host)
        digest = raw_path = None
        turned_away = ""  # what the record says of a bot check sent in the page's place
        if status == 200 and body:
            ext = guess_ext(content_type, body)
            digest, raw_path = save_raw(ws, body, ext)
            read = extract(ws, raw_path, ext, content_type, url)
            if bot_check(read):
                # A refusal like any other: recorded, nothing of it kept as the page's text, and never got past.
                turned_away = error = blocked_said(read.title, read.text)
                counts["refused"] = counts.get("refused", 0) + 1
            elif read.text is not None:
                keep_text(con, url, read)
            counts["ok"] += not turned_away
            if not turned_away and url.endswith("-index.htm") and sec_archive(url) and sec_archive(final):
                cited_by = con.execute("SELECT note_file, source_key, line_no, citation FROM sources WHERE url=?", (url,)).fetchall()
                for document in filing_documents(decode_bytes(body, content_type), url):
                    for note_file, key, line_no, citation in cited_by:
                        con.execute("INSERT OR IGNORE INTO sources(note_file, source_key, url, origin, line_no, citation)"
                                    " VALUES (?,?,?,?,?,?)", (note_file, key, document, "filing_document", line_no, citation))
                    queue.append(document)
        else:
            left = ("refused" if status in REFUSED else "reserved" if (error or "").startswith(RESERVED_SAID)
                    else "failed")
            counts[left] = counts.get(left, 0) + 1
        at, kind = now(), None
        if turned_away:
            con.execute("DELETE FROM documents WHERE url=?", (url,))
            con.execute("INSERT OR REPLACE INTO fetch_failures(url, kind, since, fetched_at) VALUES (?,?,?,?)",
                        (url, "refused", failing_since(con, url, "refused", at), at))
        elif not (status == 200 and body):
            kind = failure_kind(status, error)
            if kind == "no_such_host":
                if not resolving:
                    resolving = dns_works(con, host, answered, look=resolving is None)
                kind = kind if resolving else "failed"
            con.execute("INSERT OR REPLACE INTO fetch_failures(url, kind, since, fetched_at) VALUES (?,?,?,?)",
                        (url, kind, failing_since(con, url, kind, at), at))
        else:
            con.execute("DELETE FROM fetch_failures WHERE url=?", (url,))
        con.execute("INSERT OR REPLACE INTO fetches(url, final_url, http_status, content_type, bytes, sha256, raw_path, fetched_at, error)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", (url, final, status, content_type, len(body), digest, raw_path, at, error))
        con.commit()
        if turned_away:
            say(f"blocked {shown(url[:110])} ({shown(turned_away)}: recorded as a refusal, and not asked again; open it in "
                f"a browser, save the page, and run `{identity.SLUG} import-text {shown(url[:110])} PAGE`)")
        elif status == 200 and body:
            say(f"fetched {shown(url[:110])} ({len(body):,} bytes)")
        elif status in REFUSED:
            say(f"refused {shown(url[:110])} ({shown(error or f'HTTP {status}')}: recorded, and not asked again; gather its "
                f"text by hand and run `{identity.SLUG} import-text`)")
        elif (error or "").startswith(RESERVED_SAID):
            say(f"example {shown(url[:110])} (a made-up address, {RESERVED_SAID})")
        else:
            say(f"failed  {shown(url[:110])} ({shown(error or f'HTTP {status} with an empty body')})")
    # A JSON source listed to be read after it was fetched is read from the copy kept, and one taken off the list
    # loses the text read from it. Nothing is fetched for either.
    counts.update({f"json_{what}": count for what, count in sync_json(ws, con).items() if count})
    return counts


def reread(ws: Workspace, con: sqlite3.Connection, marked: list[tuple[str, str]] | None = None) -> dict[str, int]:
    """Read the text again from the raw copy of every page fetched, as this version reads a page, without fetching
    anything. A page whose copy is missing, or whose text can't be read now (a PDF with no pdftotext on the path), keeps
    the text it has. JSON is read as `[sources] read_json` now lists it: the text read from the JSON of an address no
    longer listed is dropped (plain `fetch` does as much for JSON alone, see `sync_json`).

    Text gathered by hand and loaded by `import_text` is kept too, whatever its address's copy would read as now. It's
    there because the copy doesn't hold what the page shows its reader: a page laid out by a script keeps its words
    where this reads none, and a site that doesn't trust a client sends something else in the page's place. Only a JSON
    address the workspace now lists is read in its place, as `sync_json` reads it.

    A copy that reads as a bot check (`bot_check`) is recorded as one, as `fetch` records it, and `marked` gets its
    address and what the record now says; one recorded so before that no longer reads as one has its text back.

    Returns how many were read and how many kept, with how many of those kept were gathered by hand and how many were
    dropped, when any were."""
    raw = (ws.data / "raw").resolve()
    listed = json_addresses(ws)
    by_hand = {url for url, how in con.execute("SELECT url, extractor FROM documents") if how is not None and how not in EXTRACTORS}
    counts = {"read": 0, "kept": 0}
    for url, content_type, raw_path, error in con.execute(
            "SELECT url, content_type, raw_path, error FROM fetches WHERE http_status = 200 AND raw_path IS NOT NULL"
            " ORDER BY url").fetchall():
        if url in by_hand and url not in listed:
            counts["kept"] += 1
            counts["by_hand"] = counts.get("by_hand", 0) + 1
            continue
        full = (ws.root / raw_path).resolve()
        read = Extracted(None, None, "")
        if full.is_relative_to(raw) and full.is_file():
            read = extract(ws, raw_path, Path(raw_path).suffix, content_type or "", url)
        if bot_check(read) and not url.startswith(LOCAL):
            if not blocked(error):
                said = blocked_said(read.title, read.text)
                record_blocked(con, url, said, str(con.execute("SELECT fetched_at FROM fetches WHERE url=?", (url,)).fetchone()[0]))
                counts["blocked"] = counts.get("blocked", 0) + 1
                if marked is not None:
                    marked.append((url, said))
            continue
        if blocked(error) and read.text is not None:
            # Recorded as a bot check before, by a test this version no longer holds it to: it's the page after all.
            con.execute("UPDATE fetches SET error=NULL WHERE url=?", (url,))
            con.execute("DELETE FROM fetch_failures WHERE url=?", (url,))
        if read.text is None:
            if url not in listed and con.execute("DELETE FROM documents WHERE url=? AND extractor='json'", (url,)).rowcount:
                counts["dropped"] = counts.get("dropped", 0) + 1
            else:
                counts["kept"] += 1
            continue
        keep_text(con, url, read)
        counts["read"] += 1
    con.commit()
    # An imported file isn't in the pass above. Its JSON is read, or dropped, as the setting says.
    synced = sync_json(ws, con)
    counts["read"] += synced["read"]
    if synced["dropped"]:
        counts["dropped"] = counts.get("dropped", 0) + synced["dropped"]
    return counts


# The answers by which a site refuses a client, as against failing some other way.
REFUSED = (401, 403, 429, 451)
# What a fetch's record says, at its start, when the site answered with a bot check in the page's place.
BLOCKED_SAID = "answered with a bot check, not the page"


def bot_check(read: Extracted) -> bool:
    """Whether what was read from a page is a bot check a site sent in its place (`entry_details.challenge`): a refusal
    of this client, not the page. Only `fetch` and `fetch --reread` hold a page to this, and each says what it marks."""
    return read.text is not None and entry_details.challenge(read.text, read.title or "")


def stored_bot_checks(con: sqlite3.Connection, only: str | None = None) -> list[str]:
    """Each fetched address whose stored text reads as a bot check (`bot_check`), as a version before this test was
    there stored it, in order; or, given `only`, that address if it's one. Only reads: `fetch --reread` is what records
    each as the refusal it is. Text gathered by hand is the person's to judge, and `import-text` warns of it when it's
    loaded."""
    return [url for url, title, text, how in con.execute(
        "SELECT d.url, d.title, d.text, d.extractor FROM documents d JOIN fetches f ON f.url = d.url WHERE "
        "f.http_status = 200 AND f.raw_path IS NOT NULL AND d.text_chars < ? AND (? IS NULL OR d.url = ?) ORDER BY d.url",
        (entry_details.PLACEHOLDER_CHARS, only, only))
        if how in EXTRACTORS and not url.startswith(LOCAL) and bot_check(Extracted(title, text, ""))]


def stale_bot_checks(con: sqlite3.Connection) -> frozenset[str]:
    """The addresses `stored_bot_checks` gives, or none when an older database hasn't the tables to hold any. Their text
    is a bot check's, not the page's, so nothing is judged against it until `fetch --reread` records each as refused."""
    tables = {name for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return frozenset(stored_bot_checks(con)) if {"documents", "fetches"} <= tables else frozenset()


def stale_said(urls: Iterable[str]) -> str:
    """Why nothing was judged against sources whose stored text reads as a bot check (`stale_bot_checks`)."""
    shown_as = ", ".join(urls)
    return (f"the text stored for {shown_as} reads as a bot check, not the page, as a version before this one kept it, "
            f"so nothing is judged against it: run `{identity.SLUG} fetch --reread`, then save the page from your browser "
            f"and load it with `{identity.SLUG} import-text URL PAGE`")


def blocked_said(title: str | None, text: str | None) -> str:
    """What a fetch's record says of a bot check, with the title, or failing that the words, the site sent."""
    shown_as = " ".join((title or text or "").split())[:80]
    return BLOCKED_SAID + (f' ("{shown_as}")' if shown_as else "")


def blocked(error: str | None) -> bool:
    """Whether a fetch's record says the site answered with a bot check, before any text was gathered by hand."""
    return (error or "").startswith(BLOCKED_SAID)


def record_blocked(con: sqlite3.Connection, url: str, said: str, at: str) -> None:
    """Record that an address answered with a bot check: as a refusal, with nothing of it kept as the page's text. The
    copy stays where it was saved, for anyone who wants to see what was sent."""
    con.execute("DELETE FROM documents WHERE url=?", (url,))
    con.execute("UPDATE fetches SET error=? WHERE url=?", (said, url))
    con.execute("INSERT OR REPLACE INTO fetch_failures(url, kind, since, fetched_at) VALUES (?,?,?,?)",
                (url, "refused", failing_since(con, url, "refused", at), at))


def gathered_note(status: int | None, method: str, captured_at: str, error: str | None = None) -> str | None:
    """What a fetch's record says once the address's text has been loaded by `import_text`: what the fetch itself came
    to, then how and when the text was gathered. None for a fetch that succeeded: nothing went wrong with it, and the
    text's own record says how the text was had. A page the site answered with a bot check in place of is no success:
    `error`, what the record said before, says so."""
    if status == 200 and not blocked(error):
        return None
    outcome = (error.split(";")[0] if error and blocked(error) else "refused the automated fetch" if status in REFUSED else
               f"the fetch failed (HTTP {status})" if status else "the fetch failed")
    return f"{outcome}; text gathered {method}" + (f" at {captured_at}" if captured_at else "")


# When a fetch's record says the text was gathered, as `gathered_note` writes it.
GATHERED_AT = re.compile(r"; text gathered .*? at (?P<at>[^;]+)$")


def gathered_by_hand(ws: Workspace, con: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Each address whose text was gathered by hand and loaded by `import_text`, with how and when it was gathered, as
    {address: (method, captured_at)}. When is the fetch's record of it, or, for a fetch that worked and so carries no
    note, the last line of data/raw/browser_capture.jsonl for the address; "" when neither says."""
    hand = {url: how for url, how in con.execute("SELECT url, extractor FROM documents") if how is not None and how not in EXTRACTORS}
    if not hand:
        return {}
    when: dict[str, str] = {}
    capture = ws.data / "raw" / "browser_capture.jsonl"
    if capture.is_file():
        for line in capture.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
                url = clean_url(str(record["url"]))
            except (ValueError, KeyError, TypeError):
                continue
            if url in hand:
                when[url] = str(record.get("captured_at") or "")
    for url, error in con.execute("SELECT url, error FROM fetches WHERE error IS NOT NULL"):
        noted = GATHERED_AT.search(error) if url in hand else None
        if noted:
            when[url] = noted.group("at").strip()
    return {url: (how, when.get(url, "")) for url, how in hand.items()}


class CaptureError(ValueError):
    """A line of a file of text gathered by hand that can't be loaded. The message names the file and line."""


def capture_problem(record: Any) -> str:
    """What's wrong with one line of a file of text gathered by hand, or "" when it can be loaded."""
    if not isinstance(record, dict):
        return "each line must be one JSON object"
    url, text = record.get("url"), record.get("text")
    if not (isinstance(url, str) and urllib.parse.urlparse(url.strip()).scheme in ("http", "https")
            and urllib.parse.urlparse(url.strip()).hostname):
        return "\"url\" must be the http or https address the notes cite"
    if not (isinstance(text, str) and text.strip()):
        return "\"text\" must be the page's text, and not empty"
    wrong = [field for field in ("title", "captured_at", "method") if field in record and not isinstance(record[field], str)]
    return f"{', '.join(repr(field) for field in wrong)} must be text" if wrong else ""


def gathered_warning(url: str, title: str | None, text: str) -> str:
    """What to say of text gathered by hand that reads as a bot check (`bot_check`). It's loaded as given all the same:
    only the person who gathered it knows what the page showed them."""
    shown_as = " ".join((title or text or "").split())[:80]
    return (f"{shown(url)}: the text loaded for it reads as a bot check (\"{shown(shown_as)}\"). It was loaded as you gave "
            f"it; if it isn't the page, open the page in a browser, let it load, and run `{identity.SLUG} import-text` again.")


def capture_file(ws: Workspace) -> Path:
    """Where `import-text` looks for text gathered by hand when it's given no file."""
    return ws.data / "raw" / "browser_capture.jsonl"


def import_text(ws: Workspace, con: sqlite3.Connection, path: Path | None = None, uncited: list[str] | None = None,
                warnings: list[str] | None = None) -> int:
    """Load page text gathered another way than by this tool's reading of a fetch, from data/raw/browser_capture.jsonl:
    one JSON object a line, with url, title, text, captured_at and method. It's for a site that refuses automated
    clients, and equally for an address that fetched but whose copy holds no text this reads.

    The fetch's own record is kept true. A refusal is noted as one, another failure as that failure, and a fetch that
    succeeded as nothing at all: its record carries no note of anything going wrong, and loses one an earlier version
    left there. Text that reads as a bot check is loaded all the same, and `warnings` gets a line saying so."""
    path = path or capture_file(ws)
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise CaptureError(f"{path} isn't UTF-8 text. Save it as UTF-8 and run this again. Nothing was loaded.") from None
    pages = []
    # Every line is read before any is loaded, so a file with a bad line loads nothing and can be fixed and run again.
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as problem:
            raise CaptureError(f"{path}:{number}: not a JSON object ({problem.msg}). Nothing was loaded.") from None
        wrong = capture_problem(record)
        if wrong:
            raise CaptureError(f"{path}:{number}: {wrong}. Nothing was loaded.")
        pages.append(record)
    if uncited is not None:
        cited = {url for (url,) in con.execute("SELECT DISTINCT url FROM sources")}
        uncited.extend(url for url in dict.fromkeys(clean_url(record["url"]) for record in pages) if url not in cited)
    loaded = 0
    for record in pages:
        url, text, method = clean_url(record["url"]), tidy(record["text"]), record.get("method", "by hand")
        read = Extracted(record.get("title"), text, method)
        if warnings is not None and bot_check(read):
            warnings.append(gathered_warning(url, read.title, text))
        keep_text(con, url, read)
        fetched = con.execute("SELECT http_status, error FROM fetches WHERE url=?", (url,)).fetchone()
        if fetched:
            con.execute("UPDATE fetches SET error=? WHERE url=?",
                        (gathered_note(fetched[0], method, record.get("captured_at", ""), fetched[1]), url))
        loaded += 1
    con.commit()
    return loaded


# How text loaded from a page saved from a browser was gathered, as `import_page` records it.
SAVED_PAGE = "from a saved file"


def import_page(ws: Workspace, con: sqlite3.Connection, url: str, path: Path, title: str = "", captured_at: str = "",
                warnings: list[str] | None = None) -> int:
    """Load a page saved from a browser (HTML, PDF or text) as the text of an address the notes cite, read as a fetch
    of it would be read. The file is kept by its hash beside the fetched copies, and the fetch's own record stays true,
    as `import_text` keeps it. Returns the number of characters read; raises CaptureError, saying why, when the address
    isn't cited or nothing can be read from the file."""
    url = clean_url(url)
    if not con.execute("SELECT 1 FROM sources WHERE url=?", (url,)).fetchone():
        raise CaptureError(f"no note cites {url}. Write it as the Sources entry writes it, or run `{identity.SLUG} "
                           "sources` if a note was just changed. Nothing was loaded.")
    body = path.read_bytes()
    known = {".htm": ".html", ".html": ".html", ".pdf": ".pdf", ".txt": ".txt", ".md": ".txt"}
    ext = known.get(path.suffix.lower()) or guess_ext("", body)
    kept = ws.data / "raw" / f"{hashlib.sha256(body).hexdigest()[:20]}{ext}"
    there = kept.exists()
    _, raw_path = save_raw(ws, body, ext)
    read = extract(ws, raw_path, ext, "", url)
    if read.text is None or not read.text.strip():
        if not there:
            (ws.root / raw_path).unlink(missing_ok=True)
        reason = ("PDF text is read with pdftotext, which isn't on the path" if ext == ".pdf" and not shutil.which("pdftotext")
                  else "save the page as HTML, PDF or text" if ext not in (".html", ".pdf", ".txt")
                  else "the file holds no text")
        raise CaptureError(f"{path}: no text could be read from it: {reason}. Nothing was loaded.")
    if warnings is not None and bot_check(read):
        warnings.append(gathered_warning(url, title or read.title, read.text))
    keep_text(con, url, dataclasses.replace(read, title=title or read.title, how=SAVED_PAGE))
    fetched = con.execute("SELECT http_status, error FROM fetches WHERE url=?", (url,)).fetchone()
    if fetched:
        con.execute("UPDATE fetches SET error=? WHERE url=?",
                    (gathered_note(fetched[0], SAVED_PAGE, captured_at or datetime.now(UTC).date().isoformat(), fetched[1]), url))
    con.commit()
    return len(read.text)


def sync_json(ws: Workspace, con: sqlite3.Connection) -> dict[str, int]:
    """Bring the JSON held as text into line with `[sources] read_json`, from the copies kept and without fetching.
    Each listed address whose copy is stored but not yet read as JSON is read, a fetched one and an imported file
    alike, in place of any text gathered for it by hand; and the text read from the JSON of an address no longer listed
    is dropped, so the setting says what's read. No other source's text is touched. Returns how many were read and
    how many dropped."""
    listed = json_addresses(ws)
    counts = {"read": 0, "dropped": 0}
    for (url,) in con.execute("SELECT url FROM documents WHERE extractor='json' ORDER BY url").fetchall():
        if url not in listed:
            con.execute("DELETE FROM documents WHERE url=?", (url,))
            counts["dropped"] += 1
    raw = (ws.data / "raw").resolve()
    for address in sorted(listed):
        stored = con.execute("SELECT content_type, raw_path FROM fetches WHERE url=?", (address,)).fetchone()
        if not (stored and stored[1] and stored[1].endswith(".json")):
            continue
        full = (ws.root / stored[1]).resolve()
        if con.execute("SELECT 1 FROM documents WHERE url=? AND extractor='json'", (address,)).fetchone() or not (
                full.is_relative_to(raw) and full.is_file()):
            continue
        read = extract(ws, stored[1], ".json", stored[0] or "", address)
        if read.text is None:
            continue
        named = con.execute("SELECT file_name FROM local_files WHERE address=?", (address,)).fetchone()
        keep_text(con, address, Extracted(named[0] if named else read.title, read.text, read.how))
        counts["read"] += 1
    con.commit()
    return counts


def listed_json(ws: Workspace, con: sqlite3.Connection) -> dict[str, str]:
    """How each address under `[sources] read_json` stands, so a mistyped one isn't a setting that quietly does
    nothing: "read" when its JSON is held as text; "unread" when a copy is stored as JSON but no text is read from it,
    which after a `fetch` means it isn't JSON that can be read; "not_json" when what's stored isn't JSON; "uncited"
    when no note gives the address; and "pending" when a note does but nothing is stored for it yet."""
    found: dict[str, str] = {}
    for address in sorted(json_addresses(ws)):
        stored = con.execute("SELECT raw_path FROM fetches WHERE url=?", (address,)).fetchone()
        if not (stored and stored[0]):
            cited = con.execute("SELECT 1 FROM sources WHERE url=?", (address,)).fetchone()
            found[address] = "pending" if cited else "uncited"
        elif not stored[0].endswith(".json"):
            found[address] = "not_json"
        else:
            read = con.execute("SELECT 1 FROM documents WHERE url=? AND extractor='json'", (address,)).fetchone()
            found[address] = "read" if read else "unread"
    return found


# The kind of text each local file is read as, by its suffix. Anything else is told apart by its first bytes, as a
# fetched body is, and kept without text when it isn't one of these.
LOCAL_KINDS = {".pdf": ".pdf", ".htm": ".html", ".html": ".html", ".xml": ".xml", ".txt": ".txt", ".md": ".txt",
               ".csv": ".csv", ".eml": ".eml", ".json": ".json"}


@dataclass(frozen=True)
class Imported:
    """What `import_file` did: the address the file is held under, the notes and key it was filed under, and how much
    text was read from it (None when none could be)."""
    address: str
    notes: tuple[str, ...]
    key: str
    text_chars: int | None
    how: str
    # Whether a Sources entry already named the file, or it was filed under the key by this import alone.
    named: bool


class NotImported(ValueError):
    """A local file can't be imported as asked. The message says why and what to do."""


def local_address(ws: Workspace, con: sqlite3.Connection, path: Path, key: str, note: str = "") -> tuple[str, list[str], bool]:
    """Where an imported file belongs: the `file:` address a Sources entry gives the key, with the notes whose entry it
    is, or when no entry names a file, `file:` and the file's name, filed under the key in the one note that can take
    it (`import_file` then adds part of the file's hash, so two files of one name stay apart). The third value says
    whether an entry named it. Raises NotImported when that's ambiguous."""
    record_sources(ws, con)
    names = [p.name for p in note_files(ws)]
    if note and note not in names:
        raise NotImported(f"There's no note called {note} in {notes_folder(ws)}.")
    rows = con.execute("SELECT DISTINCT url, note_file FROM sources WHERE source_key=? AND url LIKE 'file:%' AND origin='cited'"
                       " ORDER BY note_file", (key,)).fetchall()
    rows = [(url, name) for url, name in rows if not note or name == note]
    addresses = sorted({url for url, _ in rows})
    if len(addresses) > 1:
        raise NotImported(f"{key} names more than one file ({', '.join(addresses)}). Say which note's with --note.")
    if addresses:
        return addresses[0], [name for _, name in rows], True
    folder = notes_folder(ws)
    defining = [name for name in names if any(
        listed == key for _, listed in source_entries((folder / name).read_text(encoding="utf-8")))]
    chosen = note or (defining[0] if len(defining) == 1 else names[0] if len(names) == 1 else "")
    if not chosen:
        raise NotImported(f"No Sources entry names a file for {key}, and it isn't clear which note it belongs to. "
                          "Say which with --note, or write the file's address in the entry, as `file:"
                          f"{path.name.replace(' ', '_')}`.")
    return LOCAL + path.name.replace(" ", "_"), [chosen], False


def import_file(ws: Workspace, con: sqlite3.Connection, path: Path, key: str, note: str = "") -> Imported:
    """Store a local file as the source behind a key: its bytes kept by their hash under data/raw/, its text read as a
    fetched file's would be, and where it came from recorded. The file is read, never run. Raises NotImported for a
    file that isn't there or is too large, or a key that doesn't say where it belongs."""
    if not path.is_file():
        raise NotImported(f"There's no file at {path}.")
    if path.stat().st_size > MAX_BYTES:
        raise NotImported(f"{path} is larger than the {MAX_BYTES // (1024 * 1024)} MB a source may be.")
    address, notes, named = local_address(ws, con, path, key, note)
    body = path.read_bytes()
    ext = LOCAL_KINDS.get(path.suffix.lower()) or guess_ext("", body)
    digest, raw_path = save_raw(ws, body, ext)
    if not named:
        # Two data rooms can each hold a deck.pdf, so an address no entry wrote carries part of the file's hash, and
        # the key's earlier file is let go: a key imported again stands on the new file alone.
        stem, dot, suffix = address.rpartition(".")
        address = f"{stem}-{digest[:8]}.{suffix}" if dot and "/" not in suffix else f"{address}-{digest[:8]}"
    # Read once the address is settled: it decides whether a JSON file is read.
    read = extract(ws, raw_path, ext, "", address)
    if not named:
        for name in notes:
            con.execute("DELETE FROM sources WHERE note_file=? AND source_key=? AND origin='imported'", (name, key))
            con.execute("INSERT OR IGNORE INTO sources(note_file, source_key, url, origin, line_no, citation) VALUES (?,?,?,?,?,?)",
                        (name, key, address, "imported", None, f"imported from {path.name}"))
    con.execute("INSERT OR REPLACE INTO local_files VALUES (?,?,?,?,?,?,?)",
                (address, path.name, str(path.resolve()), digest, raw_path, len(body), now()))
    con.execute("INSERT OR REPLACE INTO fetches(url, final_url, http_status, content_type, bytes, sha256, raw_path, fetched_at, error)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (address, address, None, f"local file ({ext.lstrip('.')})", len(body), digest, raw_path, now(), None))
    con.execute("DELETE FROM documents WHERE url=?", (address,))
    pages.record(con, address, None)
    if read.text is not None:
        # A PDF from a data room keeps its pages, so a pinpoint such as `S7 p.12` can be held to one.
        keep_text(con, address, Extracted(read.title or path.name, read.text, read.how, read.pages))
    con.commit()
    return Imported(address, tuple(notes), key, None if read.text is None else len(read.text), read.how, named)


# ---------------------------------------------------------------- SEC structured data

def companies(ws: Workspace) -> list[tuple[int, str]]:
    """The companies whose SEC data the workspace asks for, as (CIK, name), from `[[sec.company]]` in its settings."""
    return [(int(entry["cik"]), str(entry.get("name", ""))) for entry in ws.config().get("sec", {}).get("company", [])]


def load_sec(ws: Workspace, con: sqlite3.Connection, get: Callable[[str], Response] | None = None,
             say: Callable[[str], None] = print) -> int:
    """Load each company's tagged facts and its list of filings from the SEC's data service. Returns how many of those
    requests failed."""
    get = get or http_get
    failed = 0
    for cik, name in companies(ws):
        con.execute("INSERT OR IGNORE INTO companies(cik, name) VALUES (?,?)", (cik, name))
        status, _, _, body, error = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        if status == 200:
            save_raw(ws, body, ".json", sub="raw/xbrl")
            data = json.loads(body)
            entity = data.get("entityName", name)
            con.execute("DELETE FROM xbrl_facts WHERE cik=?", (cik,))
            rows = [(cik, entity, taxonomy, concept, info.get("label"), unit, fact.get("start"), fact.get("end"),
                     fact.get("val"), fact.get("fy"), fact.get("fp"), fact.get("form"), fact.get("filed"),
                     fact.get("accn"), fact.get("frame"))
                    for taxonomy, concepts in data.get("facts", {}).items()
                    for concept, info in concepts.items()
                    for unit, facts in info.get("units", {}).items()
                    for fact in facts]
            con.executemany("INSERT INTO xbrl_facts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            con.execute("UPDATE companies SET facts_loaded=?, name=? WHERE cik=?", (len(rows), entity, cik))
            say(f"facts   {shown(entity)[:34]:<34} {len(rows):>7} rows")
        else:
            con.execute("UPDATE companies SET note=? WHERE cik=?", (f"companyfacts: {error or status}", cik))
            say(f"facts   {shown(name)[:34]:<34} FAILED {shown(str(error or status))}")
            failed += 1
        status, _, _, body, error = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if status != 200:
            say(f"filings {shown(name)[:34]:<34} FAILED {shown(str(error or status))}")
            failed += 1
            con.commit()
            continue
        save_raw(ws, body, ".json", sub="raw/xbrl")
        data = json.loads(body)
        entity = data.get("name", name)
        blocks = [data.get("filings", {}).get("recent", {})]
        for extra in data.get("filings", {}).get("files", []):
            more_status, _, _, more_body, _ = get("https://data.sec.gov/submissions/" + extra["name"])
            if more_status == 200:
                blocks.append(json.loads(more_body))
        loaded = 0
        for block in blocks:
            accessions = block.get("accessionNumber", [])
            blank = [""] * len(accessions)
            for i, accession in enumerate(accessions):
                document = block["primaryDocument"][i]
                folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"
                con.execute("INSERT OR REPLACE INTO filings VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (cik, entity, accession, block["form"][i], block["filingDate"][i], block["reportDate"][i],
                             document, block.get("primaryDocDescription", blank)[i], block.get("items", blank)[i],
                             folder + document if document else folder))
                loaded += 1
        con.execute("UPDATE companies SET filings_loaded=? WHERE cik=?", (loaded, cik))
        con.commit()
        say(f"filings {shown(entity)[:34]:<34} {loaded:>7} rows")
    return failed


# ---------------------------------------------------------------- figures against their cited source

def figures_at(text: str) -> Iterator[tuple[int, int, str, float, int, str]]:
    """The figures in a row worth looking for, as (start, end, as written, value, decimal places, unit). Years, and
    whole numbers under 100 written without a comma, are left out: they're dates, counts and section numbers far more
    often than measurements, but not one of 10 or more in cents (`CENTS`), which a source writes in figures, where it
    may spell out "three cents". Web addresses are blanked first, so the places are the row's own."""
    text = measures.blank(text, URL)
    for match in NUMBER.finditer(text):
        raw = match.group(1)
        unit = UNIT.match(text[match.end():match.end() + 10])
        plain = raw.replace(",", "")
        value = float(plain)
        decimals = len(plain.split(".")[1]) if "." in plain else 0
        cents = bool(unit and unit.group(1) in CENTS) and value >= 10
        if decimals == 0 and "," not in raw and ((value < 100 and not cents) or 1900 <= value <= 2100):
            continue
        yield match.start(1), match.end(1), raw, value, decimals, unit.group(1) if unit else ""


def numbers_in(text: str) -> Iterator[tuple[str, float, int, str]]:
    """The figures in a row worth looking for, as (as written, value, decimal places, unit)."""
    for _, _, raw, value, decimals, unit in figures_at(text):
        yield raw, value, decimals, unit


def doc_numbers(text: str, forms: frozenset[str] = ANY_FORM) -> list[float]:
    """Every number a source's text holds, in order of size, or only those it writes in one of `forms` (`written_as`)."""
    return sorted({float(match.group(1).replace(",", "")) for match in DOC_NUMBER.finditer(text)
                   if forms == ANY_FORM or written_as(text, match.start(1), match.end(1)) in forms})


def find_number(sorted_values: list[float], value: float, decimals: int, cjk: bool = False,
                shifted: bool = True) -> tuple[str | None, float | None]:
    """How a source holds a figure, and the number that matched: "exact", at another scale (thousands, millions,
    billions), or "rounded" when the source writes it with more decimal places. Pages in Chinese count in ten-thousands
    and hundred-millions, so for those a shift of ten or a hundred is tried as well. Without `shifted`, as for a figure
    in cents, only "exact" and "rounded" are. (None, None) when it's absent."""
    tolerance = 0.5 * 10 ** (-decimals) + 1e-9
    scales = [("exact", 1.0)]
    if shifted:
        scales += [("x1000", 1e3), ("x1e6", 1e6), ("x1e9", 1e9), ("/1000", 1e-3)]
    if cjk and shifted:
        scales += [("cjk x10", 10.0), ("cjk x100", 100.0), ("cjk /10", 0.1), ("cjk /100", 0.01), ("cjk x1e4", 1e4)]
    scales.append(("rounded", 1.0))
    for kind, scale in scales:
        low, high = (value - tolerance) * scale, (value + tolerance) * scale
        if kind == "exact":
            low, high = value - 1e-9, value + 1e-9
        at = bisect.bisect_left(sorted_values, low)
        if at < len(sorted_values) and sorted_values[at] <= high:
            return kind, sorted_values[at]
    return None, None


def keys_by_note(con: sqlite3.Connection, names: list[str], borrows: dict[str, str]) -> dict[str, dict[str, list[str]]]:
    """For each note, the URLs behind each source key it can use: its own, and for a key it doesn't define, those of
    the one note its workspace says it borrows from. Two notes may both have an S1, so nothing is guessed: without
    that setting a key the note doesn't define is no key at all. An address a note writes outside any Sources entry,
    as an inline link `[a paper](https://...)` or bare, is a key of its own, standing for itself: a line that writes it
    cites it (`cited_on`)."""
    own: dict[str, dict[str, list[str]]] = {name: {} for name in names}
    for note_file, key, url in con.execute("SELECT note_file, source_key, url FROM sources WHERE source_key IS NOT NULL"
                                           " OR origin='cited' ORDER BY id"):
        # An address a line writes outside any entry, in a link or bare, is cited by itself: it's its own key.
        urls = own.setdefault(note_file, {}).setdefault(key or url, [])
        if url not in urls:
            urls.append(url)
    return {name: {**own.get(borrows.get(name, ""), {}), **own[name]} for name in names}


# The letters of the key the usual `- **S1.**` gives. A word shaped like a key with these letters is read as one.
USUAL_LETTERS = "S"
KEY_LETTERS = re.compile(r"[A-Z]+")


def key_letters(key: str) -> str:
    """A key's letters: "S" of S12, "AR" of AR3."""
    match = KEY_LETTERS.match(key)
    return match.group(0) if match else ""


def key_families(paths: list[Path], borrows: dict[str, str]) -> dict[str, frozenset[str]]:
    """For each note, what a word shaped like a key must be to be read as a key it cites (`reads_as_key`). In a note
    with a Sources list to use, its own or the one note's it borrows from, that's the letters of a key the list names,
    or "S", the usual letter: so "Q3" is a quarter and "F370" a printer, unless the list has keys in Q or F, and a key
    the list lacks, a typo or a missing entry, is still read as one, and fails. A note with no list to use cites no
    keys of its own, only another note's, so for it a word is a key only when a Sources list in the workspace defines
    that very key, or when it's in S and the workspace's notes cite by keys at all. A label such as "F1" or "R1a" in a
    note that cites by links is no key, and nor is "(S2)" where no note cites by keys: `citations` warns of that once a
    note (`bracketed_keys`), rather than every line that writes S2 failing."""
    texts = {path.name: path.read_text(encoding="utf-8") for path in paths}
    placed = {name: placed_entries(text) for name, text in texts.items()}
    # What makes a note one that cites by keys: an entry under a Sources heading, or one in the usual S elsewhere. A
    # labelled point that happens to write an address, as "- R1a. A repeat, per https://...", defines its own key and
    # no family: the note's other labels (R2b, "- S2. Stage two") stay labels.
    defined = {name: {key for _, key, headed in entries if headed or key_letters(key) == USUAL_LETTERS}
               for name, entries in placed.items()}
    alone = {name: {key for _, key, _ in entries} - defined[name] for name, entries in placed.items()}
    every = frozenset(key for keys in defined.values() for key in keys)
    families: dict[str, frozenset[str]] = {}
    for name, own in defined.items():
        usable = own | defined.get(borrows.get(name, ""), set())
        if usable:
            families[name] = frozenset({USUAL_LETTERS}) | frozenset(key_letters(key) for key in usable)
        else:
            families[name] = every | (frozenset({USUAL_LETTERS}) if every else frozenset())
        families[name] |= frozenset(alone[name] | alone.get(borrows.get(name, ""), set()))
    return families


def bracketed_keys(text: str) -> dict[str, int]:
    """Each key in the usual S a note's body writes as a citation is written, in brackets that open with it, "(S1)",
    "(S1, S2)" or "(S1 p. 4)", with the line it's first written so on. Where no note cites by keys, such a word is no
    key (`key_families`): it may be a citation of a list that isn't there, or a label, as "(S2, a side test)" is, and
    `citations` warns of it once a note (`unlisted_keys`)."""
    found: dict[str, int] = {}
    for line_no, row in enumerate(text.splitlines(), 1):
        for group in BRACKETED.finditer(URL.sub(" ", row)):
            for key in KEY_TOKEN.findall(group.group(0)):
                if key_letters(key) == USUAL_LETTERS:
                    found.setdefault(key, line_no)
    return found


def reads_as_key(key: str, family: frozenset[str]) -> bool:
    """Whether a word shaped like a key is one, for a note whose `key_families` entry is `family`: its letters, or the
    word itself, are there."""
    return key in family or key_letters(key) in family


def cited_keys(ws: Workspace, con: sqlite3.Connection) -> dict[str, dict[str, list[str]]]:
    """For each note, every key it cites, with the URLs behind it: those `keys_by_note` gives, and each other word the
    note writes that reads as a key (`key_families`), behind which there's no URL. A key with no address is still the
    key a line cites, so the line's figures and quotations are judged by it, which is to say not at all, rather than by
    a source its heading names: the citation is what fails. Web addresses aren't read for keys."""
    paths = note_files(ws)
    borrows = ws.config().get("notes", {}).get("borrows", {})
    addressed = keys_by_note(con, [path.name for path in paths], borrows)
    families = key_families(paths, borrows)
    found: dict[str, dict[str, list[str]]] = {}
    for path in paths:
        written = KEY_TOKEN.findall(URL.sub(" ", path.read_text(encoding="utf-8")))
        found[path.name] = {**{key: [] for key in written if reads_as_key(key, families[path.name])}, **addressed[path.name]}
    return found


def no_address(keys: tuple[str, ...]) -> str:
    """Why a line that cites only keys with no address isn't judged against a source."""
    one = len(keys) == 1
    return (f"{' and '.join(keys)}, the key{'' if one else 's'} it cites, {'has' if one else 'have'} no address, so "
            "there's no source to judge it against; the citation is what fails")


def without_keys(row: str, known: dict[str, list[str]]) -> str:
    """A row with its source keys and their pinpoints blanked out, so the digits in "S11" or "S1 p.147" aren't read as
    a figure."""
    return KEY_TOKEN.sub(lambda match: " " if match.group(1) in known else match.group(0), pages.without_pins(row, known))


@dataclass(frozen=True)
class NoteLine:
    """One line of a note, read the way every check reads it."""
    note: str
    line_no: int
    # The line without its surrounding blanks.
    text: str
    # "heading", "prose", or "row" for a table row or a bullet. Blank lines and a table's divider aren't given.
    kind: str
    # "notes", or "sources" and "gaps" under a Sources or a Gaps and cautions heading.
    section: str
    # The keys the line cites: its own, with an address or without, or when it names none, those its heading or the
    # prose above it named.
    keys: tuple[str, ...]
    # "row" when the keys are the line's own, "section" when they're inherited.
    basis: str
    # Whether the line, its heading or the prose leading into it says its figures were worked out.
    worked_out: bool
    # The page or section each key is cited at, where the line, or the heading or prose its keys come from, gives one.
    pins: tuple[pages.Pin, ...] = ()
    # The heading the line sits under.
    heading: str = ""
    # Whether the line, its heading or the prose leading into it says its figures are the notes' own measurements, and
    # the line cites no source of its own (`cites_itself`).
    own: bool = False
    # The address a table row's first cell is, whole, in a note with no Sources list: it names what the row is about,
    # and cites nothing by itself (`subject_link`).
    subject: str = ""
    # Whether the line itself is marked as the notes' own measurements, but cites a source of its own, so it's judged.
    marked_but_cited: bool = False


def note_lines(ws: Workspace, con: sqlite3.Connection) -> Iterator[NoteLine]:
    """Every line of every note that holds anything, with the keys it cites, as `cited_keys` reads them: a key the
    line writes is its own, with or without an address, and replaces those of its heading; a link it writes adds to
    them (`binding`). A heading's keys and links, and the keys of prose under it, go to the lines below."""
    paths = note_files(ws)
    usable = cited_keys(ws, con)
    for path in paths:
        urls_by_key = usable[path.name]
        section_keys: list[str] = []
        section_pins: dict[str, pages.Pin] = {}
        heading = ""
        section = "notes"
        heading_worked_out = prose_worked_out = heading_own = prose_own = rows_led = False
        listed = by_keys(urls_by_key)
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            row = line.strip()
            own_keys, own_links = cited_parts(row, urls_by_key)
            row_keys = list(dict.fromkeys(own_keys + own_links))
            row_pins = pages.pins_in(row, urls_by_key)
            if row.startswith("#"):
                section = "sources" if SOURCES_HEADING.match(row) else "gaps" if NOT_NOTES.match(row) else "notes"
                section_keys, section_pins, heading = row_keys, row_pins, row
                heading_worked_out, prose_worked_out = any(word in row for word in WORKED_OUT), False
                heading_own, prose_own = own_marked(row), False
                yield NoteLine(path.name, line_no, row, "heading", section, tuple(row_keys), "row", heading_worked_out,
                               tuple(row_pins.values()), row, heading_own)
                continue
            if not row and rows_led:
                # A lead-in's marker covers the rows straight after it, and nothing after the blank line that ends them.
                prose_own = rows_led = False
            if not row or re.fullmatch(r"\|[\s\-:|]+\|", row):
                continue
            kind = "row" if row.startswith(("|", "- ")) else "prose"
            marked_here = own_marked(row)
            if kind == "prose":
                prose_own, rows_led = marked_here, False
            else:
                rows_led = prose_own
            marked = marked_here or heading_own or prose_own
            subject = "" if listed else unsourcing_subject(row, urls_by_key, marked)
            links = [link for link in own_links if link != subject]
            keys, basis = binding(own_keys, links, section_keys)
            cites = cites_itself(own_keys, links)
            pins = {**section_pins, **row_pins} if basis == "row" else section_pins
            if kind == "prose":
                # Prose under a heading can name the sources for the rows below it by their keys, or say they're
                # arithmetic or the notes' own measurements. A link in prose cites that prose alone: "the code is at
                # [its repo](...)" cites nothing below.
                prose_worked_out = any(word in row for word in WORKED_OUT)
                section_keys = section_keys + [key for key in own_keys if key not in section_keys]
                section_pins = {**{key: pin for key, pin in row_pins.items() if key in own_keys}, **section_pins}
            worked_out = heading_worked_out or prose_worked_out or any(word in row for word in WORKED_OUT)
            yield NoteLine(path.name, line_no, row, kind, section, tuple(keys), basis, worked_out,
                           tuple(pin for key, pin in pins.items() if key in keys), heading, marked and not cites, subject,
                           marked_here and cites)



# What a line may write with digits that is no figure: a list's number, a year, as in "[Smith 2019]".
LIST_NUMBER = re.compile(r"^\s*(?:[-*+]\s+)?\d+[.)]\s")
YEAR_LIKE = re.compile(r"(?<![\d.,])(?:1[89]|20)\d\d(?![\d.,%])")


QUOTATION_MARK = re.compile(r"[\"“”]")


def holds_claim(line: NoteLine, known: Container[str]) -> bool:
    """Whether a line of a note writes something a source must bear out: a figure, other than a year or a list's
    number, outside its addresses and keys, or a quotation."""
    body = KEY_TOKEN.sub(lambda match: " " if match.group(1) in known else match.group(0), URL.sub(" ", line.text))
    body = YEAR_LIKE.sub(" ", LIST_NUMBER.sub(" ", body))
    return line.text.startswith(">") or bool(re.search(r"\d|[\"“”]", body))


def claimed_addresses(ws: Workspace, con: sqlite3.Connection) -> set[str]:
    """Each address a note writes outside any Sources entry, in a link or bare, that a line with a figure or a
    quotation cites (`holds_claim`), itself or by its heading. A link in further reading, or in prose that only says
    where something is, is cited by no claim: nothing a note says stands or falls with it."""
    found: set[str] = set()
    known = cited_keys(ws, con)
    for line in note_lines(ws, con):
        if line.own and not QUOTATION_MARK.search(URL.sub(" ", line.text)) and not line.text.startswith(">"):
            continue  # Its figures are the notes' own, and aren't held to what it links.
        if line.section == "notes" and line.kind != "heading" and holds_claim(line, known.get(line.note, {})):
            found.update(key for key in line.keys if URL.match(key) or key.startswith(LOCAL))
    return found


class Held:
    """What the database holds of each source's text, read once: the text, the numbers in it, where each number
    stands, and whether the page is in Chinese."""

    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con
        # A bot check an older version stored as a page's text is no text of the page's (`stale_bot_checks`).
        self.bot_checks = stale_bot_checks(con)
        self._text: dict[str, str | None] = {}
        self._numbers: dict[tuple[str, frozenset[str]], list[float]] = {}
        self._places: dict[str, dict[float, list[tuple[int, int, str]]]] = {}

    def text(self, url: str) -> str | None:
        if url not in self._text:
            row = self.con.execute("SELECT text FROM documents WHERE url=?", (url,)).fetchone()
            self._text[url] = row[0] if row and row[0] and url not in self.bot_checks else None
        return self._text[url]

    def numbers(self, url: str, forms: frozenset[str] = ANY_FORM) -> list[float]:
        """Every number a source's text holds, in order of size, or only those it writes in one of `forms`."""
        if (url, forms) not in self._numbers:
            self._numbers[url, forms] = (doc_numbers(self.text(url) or "") if forms == ANY_FORM else
                                         sorted(value for value, spans in self._spans(url).items()
                                                if any(form in forms for _, _, form in spans)))
        return self._numbers[url, forms]

    def chinese(self, url: str) -> bool:
        return len(CJK.findall((self.text(url) or "")[:20000])) > 50

    def _spans(self, url: str) -> dict[float, list[tuple[int, int, str]]]:
        """Each number a source's text writes, with where and how it writes it (`written_as`) each time."""
        if url not in self._places:
            found: dict[float, list[tuple[int, int, str]]] = {}
            text = self.text(url) or ""
            for match in DOC_NUMBER.finditer(text):
                start, end = match.span(1)
                found.setdefault(float(match.group(1).replace(",", "")), []).append((start, end, written_as(text, start, end)))
            self._places[url] = found
        return self._places[url]

    def places(self, url: str, value: float, forms: frozenset[str] = ANY_FORM) -> list[tuple[int, int]]:
        """Where a source's text writes a number, in one of `forms`."""
        return [(start, end) for start, end, form in self._spans(url).get(value, []) if form in forms]


@dataclass(frozen=True)
class Located:
    """How a figure the cited sources hold was found: the status, how it matched, where, and why, if it's not plainly
    found."""
    status: str
    match_kind: str | None = None
    url: str | None = None
    number: float | None = None
    detail: str = ""


# How many places in a source the label and period around a figure are read at. A figure a long filing writes more
# often than this is common enough that where it stands says little.
MOST_PLACES = 60


def locate(held: Held, con: sqlite3.Connection, urls: list[str], value: float, decimals: int,
           pins: dict[str, pages.Pin], note: measures.Context, forms: frozenset[str] = ANY_FORM,
           shifted: bool = True) -> Located:
    """Where the cited sources hold a figure, held to the page or section a pinpoint names and to the label and period
    the note gives it, among the numbers they write in one of `forms`, at another scale too unless not `shifted`. A
    figure found only away from its pinpoint is `not_on_cited_page` or `not_in_cited_section`; found only beside
    another period or line, `beside_another_period` or `beside_another_label`."""
    hits: list[tuple[str, float, str, list[tuple[int, int]]]] = []  # kind, number, url, places
    missed_pin: tuple[str, pages.Pin, str] | None = None
    unread_pin = ""
    for url in urls:
        kind, matched = find_number(held.numbers(url, forms), value, decimals, held.chinese(url), shifted)
        if not kind or matched is None:
            continue
        places = held.places(url, matched, forms)
        pin = pins.get(url)
        if pin:
            stretches, why = pages.region(con, url, held.text(url) or "", pin)
            if stretches is None:
                unread_pin = f"{pin.shown()} not judged: {why}"
            else:
                there = pages.region_text(held.text(url) or "", stretches)
                kind, matched = find_number(doc_numbers(there, forms), value, decimals, held.chinese(url), shifted)
                if not kind or matched is None:
                    missed_pin = missed_pin or (url, pin, why)
                    continue
                places = [place for place in held.places(url, matched, forms) if pages.within(stretches, place[0])]
        hits.append((kind, matched, url, places))
    if not hits:
        if missed_pin:
            url, pin, why = missed_pin
            return Located(pages.status_for(pin), None, url, None,
                           f"in the source, but not at {pin.where}" + (f": {why}" if why else ""))
        return Located("not_found")
    hits.sort(key=lambda hit: hit[0] != "exact")
    kind, matched, url, _ = hits[0]
    if measures.unreadable(note):
        return Located("found", kind, url, matched, unread_pin)
    around = [measures.source_context(held.text(where) or "", start, end)
              for _, _, where, places in hits for start, end in places[:MOST_PLACES]]
    outcome, why = measures.verdict(note, around)
    status = {measures.OTHER_PERIOD: "beside_another_period", measures.OTHER_LABEL: "beside_another_label"}.get(outcome, "found")
    return Located(status, kind, url, matched, why or unread_pin)


# What `figures` reports in data/figures_not_found.csv: everything but a figure plainly found, or one worked out.
UNCONFIRMED = ("not_found", "source_text_unavailable", "no_source_key", "not_on_cited_page", "not_in_cited_section",
               "beside_another_period", "beside_another_label")


def readings(body: str, start: int, value: float, decimals: int, unit: str
             ) -> list[tuple[float, int, frozenset[str], bool]]:
    """Each way a note's figure is looked for, as (value, decimal places, the forms a source may write it in, whether
    it may be at another scale), the first that's found being the one taken. A figure in cents is looked for in whole
    units, "$0.62", and as written, "62 cents" or a bare 62, at its own scale only. A figure written in whole units with
    no scale of its own, "$0.30", is looked for as written, and in cents, "30 cents", at that scale only; a bare one may
    be either. A source's figure in cents is never a figure the note writes in whole units, at any scale: 62 cents is
    no $62 and no $620,000."""
    whole = frozenset({BARE, OTHERWISE})
    if unit in CENTS:
        return [(value / 100, decimals + 2, whole, False), (value, decimals, frozenset({IN_CENTS, BARE}), False)]
    found = [(value, decimals, whole, True)]
    if unit:
        return found
    if not MONEY_BEFORE.search(body, max(0, start - 6), start):
        found.append((value, decimals, frozenset({IN_CENTS}), False))
    return [*found, (value * 100, decimals - 2, frozenset({IN_CENTS}), False)]


def check_figures(ws: Workspace, con: sqlite3.Connection) -> dict[tuple[str, str], int]:
    """Look for each figure in the notes in the text of the source its row cites, at the page or section the row's
    pinpoint names, and read what stands around it there. Writes the note_figures table and
    data/figures_not_found.csv, and returns the count for each (note, status)."""
    from .arithmetic import without_conversions  # Here: arithmetic reads the notes with this module's own tools.

    con.execute("DELETE FROM note_figures")
    held = Held(con)
    paths = note_files(ws)
    usable = keys_by_note(con, [path.name for path in paths], ws.config().get("notes", {}).get("borrows", {}))
    texts = {path.name: path.read_text(encoding="utf-8") for path in paths}
    headers = {name: table_headers(text) for name, text in texts.items()}
    titles = {name: measures.title_period(text) for name, text in texts.items()}
    for line in note_lines(ws, con):
        if line.kind != "row" or line.section != "notes":
            continue
        urls_by_key = usable[line.note]
        # A figure a conversion with its rate gives, $76.0M (RMB 551.1M at 7.25), is in no source: `arithmetic` checks it,
        # and here, as in `check`, only the amount and the rate are looked for. Blanking keeps the line's length, so the
        # places read below are the row's own.
        body = without_conversions(without_keys(line.text, urls_by_key))
        have = [url for key in line.keys for url in urls_by_key.get(key, []) if held.text(url) is not None]
        pins = {url: pin for pin in line.pins for url in urls_by_key.get(pin.key, [])}
        for start, end, raw, value, decimals, unit in figures_at(body):
            if line.worked_out:
                found = Located("computed_not_checked")
            elif not line.keys:
                found = Located("no_source_key")
            elif not any(urls_by_key.get(key) for key in line.keys):
                found = Located("no_source_key", detail=no_address(line.keys))
            elif not have:
                found = Located("source_text_unavailable")
            else:
                note = measures.note_context(body, start, end, headers[line.note].get(line.line_no, []), line.heading,
                                             titles[line.note])
                located = [locate(held, con, have, amount, places, pins, note, forms, shifted)
                           for amount, places, forms, shifted in readings(body, start, value, decimals, unit)]
                found = next((one for one in located if one.status == "found"),
                             next((one for one in located if one.status != "not_found"), located[0]))
            con.execute(
                "INSERT INTO note_figures(note_file, line_no, source_keys, key_basis, number_text, value, decimals,"
                " unit, row_kind, row_text, status, match_kind, matched_url, matched_number, detail)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (line.note, line.line_no, ",".join(line.keys), line.basis, raw, value, decimals, unit,
                 "computed" if line.worked_out else "sourced", line.text[:600], found.status, found.match_kind,
                 found.url, None if found.number is None else repr(found.number), found.detail))
    con.commit()
    marks = ",".join("?" * len(UNCONFIRMED))
    with (ws.data / "figures_not_found.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["note_file", "line_no", "source_keys", "key_basis", "number_text", "unit", "status", "row_text", "detail"])
        writer.writerows(con.execute(
            # Only question marks are put into the statement. Every value is bound.
            "SELECT note_file, line_no, source_keys, key_basis, number_text, unit, status, row_text, detail FROM note_figures"  # noqa: S608
            f" WHERE status IN ({marks}) ORDER BY note_file, line_no", UNCONFIRMED))
    return {(note, status): count for note, status, count in
            con.execute("SELECT note_file, status, COUNT(*) FROM note_figures GROUP BY 1, 2 ORDER BY 1, 2")}


# ---------------------------------------------------------------- headline figures against SEC facts

def check_claims(ws: Workspace, con: sqlite3.Connection) -> dict[str, int]:
    """Compare each row of checks/xbrl_claims.csv with the fact a company tagged for that concept and period. A row
    names the company's CIK, one or more concepts separated by "|", the period, the expected value, the scale the
    value is written in, and how far off still counts. Returns the count for each status. Raises ValueError, naming
    the line, for a row it can't read."""
    path = ws.root / "checks" / "xbrl_claims.csv"
    con.execute("DELETE FROM xbrl_claims")
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        missing = [column for column in CLAIM_COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path} has no {', '.join(missing)} column. Its first line must name: {', '.join(CLAIM_COLUMNS)}.")
        rows = [(reader.line_num, row) for row in reader if row.get("claim_id") and not row["claim_id"].startswith("#")]
    for line_no, row in rows:
        try:
            cik = int(row["cik"])
            expected, scale, tolerance = float(row["expected"]), float(row["scale"] or 1), float(row["tolerance"] or 0.05)
            if scale == 0:
                raise ValueError("a scale of 0")
        except (TypeError, ValueError):
            raise ValueError(f"{path}:{line_no}: claim {row['claim_id']!r} needs a whole-number cik, a number for expected and "
                             f"tolerance, and a scale that isn't 0; it has cik {row['cik']!r}, expected {row['expected']!r}, "
                             f"scale {row['scale']!r} and tolerance {row['tolerance']!r}.") from None
        concepts = [concept.strip() for concept in (row["concepts"] or "").split("|") if concept.strip()]
        start, end = (row["period_start"] or "").strip(), (row["period_end"] or "").strip()
        marks = ",".join("?" * len(concepts))
        period = "period_start=?" if start else "period_start IS NULL"
        # Only question marks and one of two fixed conditions are put into the statement. Every value is bound.
        facts = con.execute(
            f"SELECT concept, value, form, filed FROM xbrl_facts WHERE cik=? AND concept IN ({marks}) AND period_end=?"  # noqa: S608
            f" AND {period} ORDER BY filed", [cik, *concepts, end, *([start] if start else [])]).fetchall()
        status, found, concept, form, filed, detail = "no_fact", None, None, None, None, ""
        if facts:
            matching = [fact for fact in facts if abs(fact[1] / scale - expected) <= tolerance]
            concept, value, form, filed = (matching or facts)[0]
            found, status = value / scale, "match" if matching else "MISMATCH"
            values = sorted({fact[1] for fact in facts})
            if len(values) > 1:
                detail = "values reported for this period: " + ", ".join(f"{v / scale:g}" for v in values)
        con.execute("INSERT INTO xbrl_claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["claim_id"], row["note_file"], row["description"], cik, row["concepts"], start, end,
                     expected, scale, tolerance, status, found, concept, form, filed, detail))
    con.commit()
    return dict(con.execute("SELECT status, COUNT(*) FROM xbrl_claims GROUP BY 1 ORDER BY 1").fetchall())


# ---------------------------------------------------------------- search

def build_index(con: sqlite3.Connection) -> tuple[int, int]:
    """Build the full-text index over the stored text. Returns the number of documents and their characters."""
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5("
                "url UNINDEXED, title, text, content='documents', content_rowid='rowid')")
    con.execute("INSERT INTO documents_fts(documents_fts) VALUES ('rebuild')")
    con.execute("INSERT OR REPLACE INTO index_state VALUES (1, 0)")
    con.commit()
    documents, characters = con.execute("SELECT COUNT(*), COALESCE(SUM(text_chars), 0) FROM documents").fetchone()
    return int(documents), int(characters)


def index_is_current(con: sqlite3.Connection) -> bool:
    """Whether the full-text index holds the text as it is now: built, and no document added, changed or removed since."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'documents_fts'").fetchone():
        return False
    state = con.execute("SELECT stale FROM index_state WHERE id = 1").fetchone()
    return state is not None and not state[0]


@dataclass(frozen=True)
class Hit:
    """A document that holds every term searched for."""
    url: str
    # Each (note, key) whose Sources list gives this document, or names the filing it's part of.
    keys: tuple[tuple[str, str], ...]
    # The words around each place the first term is written, with the term in square brackets. The index's own snippet
    # when the term isn't written there as given, such as a number the index read as two words.
    passages: tuple[str, ...]
    # Each (note, line) whose body cites one of those keys.
    cited_at: tuple[tuple[str, int], ...]


# How many characters either side of a hit are shown, and how many hits in one document.
AROUND = 90
HITS_SHOWN = 3


def passages(text: str, term: str, around: int = AROUND, most: int = HITS_SHOWN) -> list[str]:
    """The words around each place a term is written in a text, ignoring case, with the term in square brackets."""
    found: list[str] = []
    lowered, wanted = text.lower(), term.lower()
    at = lowered.find(wanted) if wanted else -1
    while at >= 0 and len(found) < most:
        start, end = max(0, at - around), min(len(text), at + len(term) + around)
        shown = f"{text[start:at]}[{text[at:at + len(term)]}]{text[at + len(term):end]}"
        found.append(("... " if start else "") + " ".join(shown.split()) + (" ..." if end < len(text) else ""))
        at = lowered.find(wanted, at + len(term))
    return found


def citing(ws: Workspace, con: sqlite3.Connection) -> dict[str, list[tuple[str, str, int]]]:
    """For each stored address, every (note, key, line) in the notes' bodies that cites it, by a key the note can use:
    its own, one it borrows, or one its heading or lead-in names for the rows below."""
    paths = note_files(ws)
    usable = keys_by_note(con, [path.name for path in paths], ws.config().get("notes", {}).get("borrows", {}))
    found: dict[str, list[tuple[str, str, int]]] = {}
    for line in note_lines(ws, con):
        if line.section != "notes":
            continue
        for key in line.keys:
            for url in dict.fromkeys(usable[line.note].get(key, [])):
                found.setdefault(url, []).append((line.note, key, line.line_no))
    return found


def search(con: sqlite3.Connection, terms: list[str], cited: dict[str, list[tuple[str, str, int]]] | None = None) -> list[Hit]:
    """Documents holding every term, each with the words around its hits, the keys it's listed under and, from `cited`
    (what `citing` returns), the lines of the notes that cite it."""
    query = " ".join('"{}"'.format(term.replace('"', "")) for term in terms)
    found = []
    for url, text, snippet in con.execute(
            "SELECT documents_fts.url, documents.text, snippet(documents_fts, 2, '[', ']', ' ... ', 24) FROM documents_fts"
            " JOIN documents ON documents.rowid = documents_fts.rowid WHERE documents_fts MATCH ? LIMIT 25", (query,)).fetchall():
        keys = tuple(con.execute("SELECT DISTINCT note_file, source_key FROM sources WHERE url=? AND source_key IS NOT NULL"
                                 " ORDER BY note_file, source_key", (url,)).fetchall())
        shown = passages(text or "", terms[0]) or [" ".join(snippet.split())]
        lines = tuple(dict.fromkeys((note, line) for note, _, line in (cited or {}).get(url, [])))
        found.append(Hit(url, keys, tuple(shown), lines))
    return found
