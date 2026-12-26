"""The citations check: every source key a note cites has an entry in a Sources list, every entry gives an address,
and every address was fetched, or had its text gathered by hand.

A key counts as cited wherever the note's body writes it: in a row, a bullet, a heading or the prose that leads into a
table, the places `check_figures` reads to decide which source a row cites. Web addresses aren't read for keys. A note
may also cite the keys of the one note its workspace says it borrows from, under `[notes.borrows]`, unless it defines
the same key itself, and a line can name another note's list outright: `(file 04 sources S41, S44)` cites S41 and S44
from the note whose file name starts with 04.

Not every capital letter and number is a key: "Q3" is a quarter, "R18" a filing's note page, "F370" a printer and "R1a"
a label. A word counts as a key only when its letters are those of a key the note can use, from its own Sources list or
the one it borrows from, or are "S", the letter the usual `- **S1.**` uses. A note with no Sources list to use can only
be citing another note's keys, so for it a word counts only when a Sources list in the workspace defines that very key,
or, where the notes cite by keys at all, when it's in S: a label in a note that cites by links fails nothing.
`sourcedb.key_families` gives these, and every other check reads a line's keys the same way (`sourcedb.cited_keys`). A
line written `- **S1.** ...` is a Sources entry under a Sources heading (numbered or not, or called References,
Bibliography or Works cited), or elsewhere when it writes its address bare (`sourcedb.source_entries`): "- **F1.** The
first rule" is a labelled point, not an entry with no address, and "- R1a. ..., per https://..." gives R1a its address
but makes no other R a key. Where no note has a Sources list, a key in brackets of its own, "(S1)", still reads as one,
and fails. An address a line writes outside any entry is reported only where a line with a figure or a quotation cites
it (`sourcedb.claimed_addresses`).

`drillcore citations` reports every problem here. `drillcore check` reports the same, but holds a source that hasn't
been fetched, or whose fetch failed, was refused or gave no text, as not judged rather than failed: there, a citation
stands or falls on whether its key has an address, and whether the address's text is in hand is the fetch's business.
One thing about the address is the citation's own business: whether anything is at it. A cited address that answered
404 or 410, or whose host doesn't exist, on a fetch and again on one at least an hour later (`fetch --retry-failed`), is
dead, and `check` fails its citation (`source_gone`). One failure alone could be a site's passing fault, a timeout or a
server error says nothing about the page, and a refusal says only that the site won't serve this client: those stay
not judged. A page whose text was gathered by hand is no failure at all.

Only an address read exactly as the note writes it is held to being there (`as_written`): not one this read out of a
note's words, as a filing's note page from "R18", nor one changed on the way, as a viewer's address read as the file's,
or cut where a parenthesis it opens can't be closed. And a key is dead only when every address its entries give is: one
whose original is gone but whose archived copy has text, or may yet, still stands (`examine`), whether the copy is
written beside it, on an indented line that goes on with its entry ("  Archived copy: https://..."), or in another
entry for the same key.
"""
import argparse
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import entry_details, identity, references, sourcedb, waivers
from .workspace import Workspace

Severity = Literal["error", "warning"]
# How a line cites a source, said where nothing was judged for want of one.
FORMAT = ("a key, as (S1), with an entry `- **S1.** Title. https://...` under a Sources heading, or a link to the page, as "
          "[title](https://...)")
# Another note's list, named outright: "file 04 sources S41, S44" or "file 04 source S41".
ELSEWHERE = re.compile(r"\bfile (\d{2}) sources? ((?:[A-Z]{1,2}\d{1,3}[a-z]?(?:,\s*|\s+and\s+)?)+)")


@dataclass(frozen=True)
class Finding:
    """One thing wrong with a note's citations. `line` is 0 when it's about the note as a whole, and `key` is the
    source key it's about, if any."""
    note: str
    line: int
    severity: Severity
    kind: str  # no_entry, no_url, unused, not_fetched, fetch_failed, fetch_refused, source_gone, no_text, no_lender, entry_mismatch
    message: str
    key: str = ""


@dataclass(frozen=True)
class Citation:
    """One source key a line cites, and what it comes to: "resolves" when the list it's cited from gives it an address,
    "no_url" when that list names it without one, and "no_entry" when no list the line can use names it."""
    note: str
    line: int
    key: str
    status: str
    detail: str
    text: str


def entries(path: Path) -> list[tuple[int, str]]:
    """A note's Sources entries, as (line number, key): each line written `- **S1.** ...`."""
    return sourcedb.source_entries(path.read_text(encoding="utf-8"))


def unlisted(key: str) -> str:
    """What `citations` says of a key written in brackets where no Sources list defines it (`sourcedb.bracketed_keys`)."""
    return (f"{key} is written in brackets, as a citation is, but no Sources list defines it, so it cites nothing, on "
            f"this line or another. If it cites a source, give it an entry under a Sources heading, as `## Sources` then "
            f"`- **{key}.** Title. https://...`, or cite the page with a link; if it's a label, it needs nothing.")


def json_advice(ws: Workspace, url: str) -> str:
    """What to do about a JSON source with no text. `fetch` reads a listed copy it already holds, without fetching."""
    if url in sourcedb.json_addresses(ws):
        return (f"It's listed under {sourcedb.READ_JSON} in {ws.config_path.name}, but no text is held from it: run "
                f"`{identity.SLUG} fetch`, and if that changes nothing, the copy isn't JSON that can be read.")
    return (f"JSON is kept but not read as text, so nothing is checked against it. If the notes take figures from this very file, "
            f"list its address under {sourcedb.READ_JSON} in {ws.config_path.name} and run `{identity.SLUG} fetch`, which reads "
            f"the copy kept. Figures a data service serves from other files stay with `{identity.SLUG} claims`.")


def url_problem(ws: Workspace, con: sqlite3.Connection, url: str) -> tuple[Severity, str, str] | None:
    """What stands between a cited URL and its text, as (severity, kind, message), or None when its text is stored,
    whether fetched or gathered by hand."""
    if con.execute("SELECT 1 FROM documents WHERE url=? AND text_chars > 0", (url,)).fetchone():
        if sourcedb.stored_bot_checks(con, url):
            said = sourcedb.stale_said([url])
            return "warning", "no_text", f"{said[0].upper()}{said[1:]}."
        return None
    fetched = con.execute("SELECT http_status, error, raw_path FROM fetches WHERE url=?", (url,)).fetchone()
    is_json = bool(fetched and fetched[2] and fetched[2].endswith(".json"))
    if url.startswith(sourcedb.LOCAL):
        if fetched is None:
            return "error", "not_fetched", f"{url} is a local file that hasn't been imported. Run `{identity.SLUG} import-file PATH --key KEY`."
        if is_json:
            return "warning", "no_text", f"{url} was imported, and is JSON. {json_advice(ws, url)}"
        return "warning", "no_text", f"{url} was imported, but no text was read from it, so nothing can be checked against it."
    if fetched is None:
        return "error", "not_fetched", f"{url} hasn't been fetched. Run `{identity.SLUG} fetch`."
    status, error, _ = fetched
    if sourcedb.blocked(error):
        return ("error", "fetch_refused", f"{url} {error}. That's a refusal: it's recorded and nothing is tried in its "
                f"place. Open the page in a browser, save it, and run `{identity.SLUG} import-text {url} PAGE`.")
    if status == 200 and not error:
        if is_json:
            return "warning", "no_text", f"{url} was fetched, and is JSON. {json_advice(ws, url)}"
        if not fetched[2]:
            # `fetch` kept no copy, since the page came back empty, and counts it failed: trying again may bring it.
            return ("warning", "no_text", f"{url} answered with an empty page, so nothing can be "
                    f"checked against it. Run `{identity.SLUG} fetch --retry-failed` to try again, or gather its text by hand "
                    f"and run `{identity.SLUG} import-text`.")
        if str(fetched[2]).lower().endswith(".pdf"):
            return ("warning", "no_text", f"{url} was fetched as a PDF, but no text was read from it, so nothing can be "
                    f"checked against it. A PDF is read with pdftotext: with it installed, run `{identity.SLUG} fetch "
                    f"--reread`. One that still gives no text is a scan: save its text and run `{identity.SLUG} import-text "
                    f"{url} PAGE`.")
        return ("warning", "no_text", f"{url} was fetched, but no text was read from it, so nothing can be checked against "
                "it. A page a script lays out shows its words only in a browser: gather its text by hand and run "
                f"`{identity.SLUG} import-text`.")
    said = error or f"HTTP {status}"
    if status in sourcedb.REFUSED:
        return ("error", "fetch_refused", f"{url} refused the automated fetch ({said}). The refusal is recorded and nothing "
                f"is tried in its place: open it yourself, or gather its text by hand and run `{identity.SLUG} import-text`.")
    kind, since, at = sourcedb.failure(con, url)
    if kind in sourcedb.DEAD and as_written(con, url):
        if sourcedb.confirmed_dead(kind, since, at):
            return ("error", "source_gone", f"{gone_said(url, kind, status, since, at)}: nothing is at this address. Correct "
                    "the address or cite another source. If the page opens in a browser, the site is turning this tool "
                    f"away: gather its text by hand and run `{identity.SLUG} import-text`.")
        return ("error", "fetch_failed", f"{gone_said(url, kind, status, since, at)}. If a fetch at or after "
                f"{sourcedb.confirm_by(since, at)} finds the same, nothing is at this address and its citation fails: "
                f"run `{identity.SLUG} fetch --retry-failed` then.")
    if said.startswith(sourcedb.RESERVED_SAID):
        return ("error", "fetch_failed", f"{url} is on a name kept for examples, where nothing is, so it's never fetched: "
                f"save the page and run `{identity.SLUG} import-text {url} PAGE`, or cite the real address.")
    return ("error", "fetch_failed", f"{url} failed when last fetched ({said}). Run `{identity.SLUG} fetch --retry-failed` to "
            f"try again, or gather its text by hand and run `{identity.SLUG} import-text`.")


def gone_said(url: str, kind: str | None, status: int | None, since: str | None, at: str | None) -> str:
    """How an address was found missing, as "... answered HTTP 404 when fetched at A, and again at B": first when it
    first failed so, `since`, and then when it last did, `at`, if that was another fetch."""
    answered = "named a host that didn't exist" if kind == "no_such_host" else f"answered HTTP {status}"
    return f"{url} {answered} when fetched at {since or at}" + (f", and again at {at}" if since and at and since != at else "")


def as_written(con: sqlite3.Connection, url: str) -> bool:
    """Whether a note writes this very address, as it was fetched: in a Sources entry or line of a note, whole, with no
    more of an address after it, and with every parenthesis it opens closed. One this read out of a note's words, as a
    filing's note page from "R18", or changed on the way, as the SEC's viewer address read as the file's, isn't: a page
    missing there may be the reading's mistake, not the note's."""
    depth = 0
    for character in url:
        depth += {"(": 1, ")": -1}.get(character, 0)
        if depth < 0:
            return False
    if depth:
        return False
    # The address ends there: at the line's end, a space or a closing mark, after any punctuation `clean_url` drops.
    whole = re.compile(re.escape(url) + r"[.,;:*]*(?=$|[\s)>\"`\]#])")
    return any(whole.search(citation or "") for (citation,) in con.execute(
        "SELECT citation FROM sources WHERE url=? AND origin='cited'", (url,)))


def standing(problems: dict[str, tuple[Severity, str, str] | None], origins: dict[str, str], url: str) -> bool:
    """Whether a key could still be read at an address its entry gives: its text is held, or it's written in the note
    and not found dead. A note page read out of the entry counts only once it has text."""
    problem = problems.get(url)
    return problem is None or (origins.get(url) == "cited" and problem[1] != "source_gone")


def stored_text(con: sqlite3.Connection, url: str) -> str | None:
    """The text kept for an address, with the title its page gave, to hold an entry to; None when there's none, or when
    it's a data file read as text, which has no title or authors to hold an entry to."""
    row = con.execute("SELECT title, text, extractor FROM documents WHERE url=?", (url,)).fetchone()
    if not row or not row[1] or row[2] == "json":
        return None
    return f"{row[0] or ''}\n{row[1]}"


def mismatch(con: sqlite3.Connection, note: str, line: int, key: str, written: str) -> Finding | None:
    """A Sources entry whose title is nowhere in the stored text of its address, by `entry_details.title_absent`'s
    lenient test (fewer than half its describing words there): the entry may describe another page. A warning, since
    a note's entry is often the researcher's own description of a page, and only the title is held here: authors and
    years are the reference list's to give, which `proof` holds."""
    urls = [url for (url,) in con.execute("SELECT url FROM sources WHERE note_file=? AND line_no=? AND source_key=? AND origin='cited'"
                                          " ORDER BY id", (note, line, key))]
    texts = [(url, text) for url in urls if (text := stored_text(con, url)) is not None]
    if not texts:
        return None
    words = sourcedb.FILE_ADDRESS.sub(" ", sourcedb.URL.sub(" ", written))
    title = entry_details.title_of(words, references.read_entry(words)[2])
    where = ", ".join(url for url, _ in texts)
    if entry_details.title_absent(title, "\n".join(text for _, text in texts)):
        return Finding(note, line, "warning", "entry_mismatch",
                       f"The entry for {key} gives the title \"{title}\", which isn't in the stored text of {where}: "
                       "the entry may describe another page.", key)
    return None


def examine(ws: Workspace, con: sqlite3.Connection) -> tuple[list[Citation], list[Finding]]:
    """Every citation in the workspace's notes with what it resolves to, and every problem, by note and line. Reads
    the sources table as `sources` last recorded it; `check` records it afresh first.

    Errors: a cited key no Sources list defines, an entry with no URL, a borrowed note that isn't there, and a cited
    URL never fetched or whose last fetch failed. Warnings: an entry nothing cites, and a page fetched without any text
    read from it."""
    paths = sourcedb.note_files(ws)
    names = [path.name for path in paths]
    borrows: dict[str, str] = ws.config().get("notes", {}).get("borrows", {})
    listed = {path.name: entries(path) for path in paths}
    defined = {name: {key for _, key in found} for name, found in listed.items()}
    addresses = sourcedb.keys_by_note(con, names, borrows)
    by_number = {name.split("_", 1)[0]: name for name in names}
    families = sourcedb.key_families(paths, borrows)
    cited: dict[str, set[str]] = {name: set() for name in names}
    # Keys another note cites from this one by naming it: "file 01 sources S2".
    named_from: dict[str, set[str]] = {name: set() for name in names}
    found: list[Citation] = []
    findings: list[Finding] = []

    def add(note: str, line: int, severity: Severity, kind: str, message: str, key: str = "") -> None:
        findings.append(Finding(note, line, severity, kind, message, key))

    for path in paths:
        name = path.name
        lender = borrows.get(name, "")
        if lender and lender not in defined:
            add(name, 0, "error", "no_lender", f"The workspace says this note borrows source keys from {lender}, which isn't a note here.")
        usable = defined[name] | defined.get(lender, set())
        for line_no, row in sourcedb.note_body(path):
            text = sourcedb.URL.sub(" ", row)
            for elsewhere in ELSEWHERE.finditer(text):
                other = by_number.get(elsewhere.group(1), "")
                there = addresses.get(other, {})
                for key in sourcedb.KEY_TOKEN.findall(elsewhere.group(2)):
                    if other:
                        named_from[other].add(key)
                    if key in there:
                        found.append(Citation(name, line_no, key, "resolves", f"{len(there[key])} address(es) in {other}", row))
                    else:
                        found.append(Citation(name, line_no, key, "no_entry", f"{other or 'that file'} gives no address for it", row))
                        add(name, line_no, "error", "no_entry",
                            f"{key} is cited from {other or f'file {elsewhere.group(1)}'}, which gives no address for it.", key)
                text = text.replace(elsewhere.group(0), " ")
            for key in dict.fromkeys(sourcedb.KEY_TOKEN.findall(text)):
                if key in addresses[name]:
                    found.append(Citation(name, line_no, key, "resolves", f"{len(addresses[name][key])} address(es)", row))
                elif key in usable:
                    found.append(Citation(name, line_no, key, "no_url", "the Sources list names it without an address", row))
                elif sourcedb.reads_as_key(key, families[name]):
                    found.append(Citation(name, line_no, key, "no_entry", "no Sources list this note can use names it", row))
                    elsewhere_too = sorted(other for other in defined if other != name and key in defined[other])
                    hint = (f" {', '.join(elsewhere_too)} defines it; if this note means that one, say so under [notes.borrows]."
                            if elsewhere_too else "")
                    add(name, line_no, "error", "no_entry", f"{key} is cited, but no Sources list this note can use defines it.{hint}", key)
                else:
                    continue
                cited[name].add(key)
            # A link, or an address written bare, cites the page it names, as a key does.
            for _, _, url in dict.fromkeys(sourcedb.address_spans(row)):
                if url in addresses[name]:
                    found.append(Citation(name, line_no, url, "resolves", "a link to the page", row))
        if sourcedb.USUAL_LETTERS not in families[name]:
            # No note cites by keys, so "(S2)" is no key: a citation of a list that isn't there, or a label, as "(S2, a
            # side test)". Once a note for each, rather than on every line that writes it.
            body = dict(sourcedb.note_body(path))
            text = "\n".join(body.get(number, "") for number in range(1, max(body, default=0) + 1))
            for key, line_no in sourcedb.bracketed_keys(text).items():
                if not sourcedb.reads_as_key(key, families[name]):
                    add(name, line_no, "warning", "unlisted_key", unlisted(key), key)

    claimed = sourcedb.claimed_addresses(ws, con)
    for path in paths:
        name = path.name
        with_url = {(key, line) for key, line in con.execute(
            "SELECT source_key, line_no FROM sources WHERE note_file=? AND origin='cited' AND source_key IS NOT NULL", (name,))}
        # A local file imported under a key stands in for an address its entry doesn't write.
        imported = {key for (key,) in con.execute(
            "SELECT source_key FROM sources WHERE note_file=? AND origin='imported' AND source_key IS NOT NULL", (name,))}
        borrowers = [other for other, source in borrows.items() if source == name and other in cited]
        lines = path.read_text(encoding="utf-8").splitlines()
        for line, key in listed[name]:
            listed_at = sourcedb.KEY_LINE.match(lines[line - 1])
            if (wrong := mismatch(con, name, line, key, lines[line - 1][listed_at.end():] if listed_at else "")) is not None:
                findings.append(wrong)
            if (key, line) not in with_url and key not in imported:
                add(name, line, "error", "no_url", f"The entry for {key} gives no URL.", key)
            if key not in cited[name] and key not in named_from[name] and not any(
                    key in cited[other] and key not in defined[other] for other in borrowers):
                add(name, line, "warning", "unused", f"Nothing cites {key}.", key)

        # An address a line writes outside any entry stands for itself, as its own key (`sourcedb.keys_by_note`), and
        # matters only where a line with a figure or a quotation cites it: further reading that's gone fails nothing.
        given = [(url, line, key or url, origin) for url, line, key, origin in con.execute(
            "SELECT url, line_no, source_key, origin FROM sources WHERE note_file=? AND origin IN ('cited', 'r_page')"
            " AND (source_key IS NOT NULL OR origin='cited') ORDER BY id", (name,)) if key is not None or url in claimed]
        problems = {url: url_problem(ws, con, url) for url, *_ in given}
        for url, line, key, _ in given:
            problem = problems[url]
            # A key is dead only when every address its entries give is: an archived copy beside a gone original, on its
            # line, the lines that go on with it or another entry for the key, with text or not yet found gone itself,
            # keeps it standing.
            entry = {other: origin for other, _, also, origin in given if also == key and other != url}
            instead = [other for other in entry if standing(problems, entry, other)]
            if problem and problem[1] == "source_gone" and instead:
                held = [other for other in instead if problems[other] is None]
                kind, since, at = sourcedb.failure(con, url)
                status = con.execute("SELECT http_status FROM fetches WHERE url=?", (url,)).fetchone()[0]
                problem = ("warning", "fetch_failed", f"{gone_said(url, kind, status, since, at)}: nothing is at this "
                           f"address, but the entry gives {key} another, {(held or instead)[0]}, "
                           + ("which is read instead." if held else "which is read once it has text."))
            if problem:
                add(name, line, *problem, key=key)
    return found, sorted(findings, key=lambda finding: (finding.note, finding.line, finding.severity))


def check(ws: Workspace, con: sqlite3.Connection) -> list[Finding]:
    """Check that every citation in the workspace's notes resolves, and return what doesn't, by note and line. Reads
    the notes afresh first, recording their URLs as `sources` does, so the answer is about the notes as they are now."""
    sourcedb.record_sources(ws, con)
    return examine(ws, con)[1]


def run(ws: Workspace, con: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Print each citation that doesn't resolve, then a count. Returns 1 when there's an error, else 0."""
    findings = check(ws, con)
    # A finding a row of checks/waivers.csv accepts, by its key, is listed as waived and counts as neither.
    ledger = waivers.Ledger(ws, con)
    errors = warnings = waived = 0
    for finding in findings:
        decision = ledger.decide("citations", finding.note, finding.line, finding.key, (finding.key,)) if finding.key else None
        if decision and not decision.lapsed:
            print(f"{finding.note}:{finding.line}: waived: {finding.message} {decision.waiver.said()}")
            waived += 1
            continue
        print(f"{finding.note}:{finding.line}: {finding.severity}: {finding.message}")
        if decision:
            print(f"  {waivers.lapsed_message(decision)}")
        errors += finding.severity == "error"
        warnings += finding.severity == "warning"
    for waiver in ledger.unused(("citations",)):
        print(f"{waivers.FILE.as_posix()}:{waiver.row}: warning: {waivers.unused_message(waiver)}")
        warnings += 1
    notes = len(sourcedb.note_files(ws))
    print(f"{errors} error(s), {warnings} warning(s)" + (f", {waived} waived" if waived else "") +
          f" in {notes} note{'' if notes == 1 else 's'}")
    return 1 if errors else 0
