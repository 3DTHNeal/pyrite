"""`status`: what's out of date in the workspace and the command to run next.

It reads and writes nothing of the workspace's: the database is opened read-only, or not at all when there's none
yet, and what the notes cite now is read into a database in memory, to compare with what `sources` last recorded.
"""
import argparse
import contextlib
import json
import platform
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from assay import seal as assay_seal

from . import citations, identity, overlap, record, research, sourcedb
from .workspace import Workspace

# How a cited address stands, in the order `status` lists them.
WITH_TEXT, NOT_FETCHED, MADE_UP, REFUSED, BLOCKED, FAILED, NO_TEXT = (
    "with text", "not fetched", "made up", "refused", "blocked by a bot check", "failed", "fetched, no text read")
JSON_UNREAD, PDF_UNREAD = "JSON not listed under read_json", "PDF with no text read"
TO_IMPORT, IMPORTED = "file to import", "imported file"
# What `check` leaves not judged while a cited source's text is missing: that's the step then, not how to cite.
WAITING = ("source_text_unavailable", "input_not_judged")
ORDER = (WITH_TEXT, NOT_FETCHED, MADE_UP, REFUSED, BLOCKED, FAILED, NO_TEXT, JSON_UNREAD, PDF_UNREAD, TO_IMPORT, IMPORTED)


@dataclass
class Report:
    """What `status` says: a line for each part of the workspace, and the one command to run next."""
    lines: list[tuple[str, str]] = field(default_factory=list)
    next_: str = ""

    def need(self, command: str, why: str) -> None:
        """Make `command` the next one, unless something more pressing already is."""
        self.next_ = self.next_ or f"`{identity.SLUG} {command}`, {why}"

    def advise(self, what: str) -> None:
        """Make `what`, something to do in the notes, the next step, unless something more pressing already is."""
        self.next_ = self.next_ or what


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def read_only(ws: Workspace) -> sqlite3.Connection | None:
    """The workspace's database opened so nothing can be written to it, or None when there's none yet."""
    if not ws.database_path.is_file():
        return None
    return sqlite3.connect(ws.database_path.resolve().as_uri() + "?mode=ro", uri=True)


def table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def rows(con: sqlite3.Connection, name: str, query: str) -> list[Any]:
    """A query's rows, or none when an older database hasn't the table yet."""
    return con.execute(query).fetchall() if table(con, name) else []


def cited_now(ws: Workspace) -> set[tuple[str, str | None, str]]:
    """What the notes cite as they stand, read as `sources` reads them, into a database in memory."""
    with contextlib.closing(sqlite3.connect(":memory:")) as memory:
        memory.executescript(sourcedb.SCHEMA)
        sourcedb.record_sources(ws, memory)
        return {(note, key, url) for note, key, url in memory.execute(
            "SELECT note_file, source_key, url FROM sources WHERE origin IN ('cited', 'r_page')")}


def source_states(con: sqlite3.Connection, listed: frozenset[str] = frozenset()) -> dict[str, list[tuple[str, str]]]:
    """Each cited address, with the key that cites it, by how it stands. `listed` are the addresses `[sources] read_json`
    lists: a JSON copy of one of those that has no text can't be read, which listing it again won't change."""
    texts = {url for (url,) in rows(con, "documents", "SELECT url FROM documents WHERE text_chars > 0")}
    fetched = {url: (status, error or "", size or 0, (kind or "").lower(), raw or "") for url, status, error, size, kind, raw in
               rows(con, "fetches", "SELECT url, http_status, error, bytes, content_type, raw_path FROM fetches")}
    local = {address for (address,) in rows(con, "local_files", "SELECT address FROM local_files")}
    keys: dict[str, str] = {}
    for url, key in con.execute("SELECT url, source_key FROM sources ORDER BY id"):
        keys.setdefault(url, key or "")
    states: dict[str, list[tuple[str, str]]] = {state: [] for state in ORDER}
    for url, key in keys.items():
        status, error, size, kind, raw = fetched.get(url, (None, "", 0, "", ""))
        state = (WITH_TEXT if url in texts else
                 (IMPORTED if url in local else TO_IMPORT) if url.startswith(sourcedb.LOCAL) else
                 NOT_FETCHED if url not in fetched else
                 MADE_UP if error.startswith(sourcedb.RESERVED_SAID) else
                 REFUSED if status in sourcedb.REFUSED else
                 BLOCKED if sourcedb.blocked(error) else
                 (JSON_UNREAD if raw.endswith(".json") and url not in listed else
                  PDF_UNREAD if raw.endswith(".pdf") else NO_TEXT)
                 if status == 200 and size else FAILED)
        states[state].append((url, key))
    return states


def stamp(path: Path) -> str:
    return f"{datetime.fromtimestamp(path.stat().st_mtime, UTC):%Y-%m-%dT%H:%M:%SZ}"


def report(ws: Workspace) -> Report:
    """What's out of date in the workspace, and what to run next. Raises sqlite3.Error for a database it can't read."""
    said = Report()
    said.lines.append(("workspace", f"{ws.root}" + (f" (named by {ws.origin})" if ws.origin
                                                    else " (the example)" if ws.is_example else "")))
    notes, drafts = sourcedb.note_files(ws), overlap.draft_files(ws)
    said.lines.append(("notes", f"{len(notes)} in {sourcedb.notes_folder(ws)}, {plural(len(drafts), 'draft')}"))
    if not notes:
        said.next_ = f"put your notes, as Markdown files, in {sourcedb.notes_folder(ws)}"
    opened = read_only(ws)
    if opened is None:
        said.lines.append(("sources", "none recorded yet"))
        said.need("sources", "to record the addresses the notes cite")
    else:
        with contextlib.closing(opened) as con:
            summarise(ws, con, notes, drafts, said)
    pdf = shutil.which("pdftotext")
    said.lines.append(("tools", f"Python {platform.python_version()}; pdftotext "
                       + ("found" if pdf else "not found (needed to read PDF sources)")))
    return said


def summarise(ws: Workspace, con: sqlite3.Connection, notes: list[Path], drafts: list[Path], said: Report) -> None:
    """Add what the database says, and what to run next."""
    if not table(con, "sources"):
        said.lines.append(("sources", "none recorded yet"))
        said.need("sources", "to record the addresses the notes cite")
        return
    # A row `fetch` added for a filing's document stands for the same citation, so any origin counts as recorded.
    recorded = {(note, key, url) for note, key, url in con.execute("SELECT note_file, source_key, url FROM sources")}
    stale_sources = bool(notes) and not cited_now(ws) <= recorded
    states = source_states(con, frozenset(sourcedb.json_addresses(ws)))
    listed = ", ".join(f"{len(states[state])} {state}" for state in ORDER if states[state]) or "none cited"
    if states[JSON_UNREAD]:
        # Left unread on purpose, as a data service's address usually is, it's no step to take.
        listed += (f" (list a JSON address under [sources] read_json in {ws.config_path.name}, then `{identity.SLUG} fetch`, "
                   "only if the notes take figures from that very file)")
    # A bot check an older version stored as a page's text: only `fetch --reread` records it as the refusal it is.
    stale_checks = sourcedb.stored_bot_checks(con) if table(con, "documents") and table(con, "fetches") else []
    if stale_checks:
        listed += (f"; {len(stale_checks)} stored as text that reads as a bot check, not the page, by a version before "
                   "this one held a page to that test")
    said.lines.append(("sources", listed + ("; the notes cite addresses `sources` hasn't recorded" if stale_sources else "")))
    if stale_sources:
        said.need("sources", "since the notes cite new addresses")
    if states[NOT_FETCHED]:
        said.need("fetch", f"to fetch the {len(states[NOT_FETCHED])} not fetched")
    if stale_checks:
        said.need("fetch --reread", f"to record the {plural(len(stale_checks), 'page')} stored as text that "
                  f"read{'s' if len(stale_checks) == 1 else ''} as a bot check, such as {stale_checks[0]}, as refused, "
                  "so nothing is judged against it; then save each from your browser and load it with "
                  f"`{identity.SLUG} import-text URL PAGE`")
    gather = states[MADE_UP] + states[REFUSED] + states[BLOCKED] + states[NO_TEXT]
    if not states[WITH_TEXT] and (gather or states[FAILED]):
        load(said, states)
    if table(con, "index_state"):
        fts = table(con, "documents_fts")
        said.lines.append(("index", ("current" if sourcedb.index_is_current(con) else
                                     "out of date (`search` builds it again itself)") if fts else "not built"))
    check = last_check(con)
    earlier = last_uncounted_check(con) if check is None else None
    if check is None:
        said.lines.append(("check", f"last run {earlier}, with no counts kept" if earlier else "never run"))
        if notes:
            said.need("check", "to check the notes against their sources" if not earlier else "to record its counts")
    else:
        ran_at, counts, digests = check
        now = {record.NOTES: record.digest(ws), record.SOURCES: record.sources_digest(con) if table(con, "documents") else ""}
        changed = [{record.NOTES: "notes", record.SOURCES: "sources' text"}[measure] for measure in record.DIGESTS
                   if digests.get(measure) not in (None, now[measure])]
        said.lines.append(("check", f"last run {ran_at}: {counts.get('failed', 0)} failed, "
                           f"{plural(counts.get('warnings', 0), 'warning')}, {counts.get('not judged', 0)} not judged across every check"
                           + (f"; the {' and the '.join(changed)} changed since" if changed else "")))
        if changed:
            said.need("check", f"since the {' and the '.join(changed)} changed")
    if drafts:
        present = {draft.name for draft in drafts}
        judged = {name: kept for name, kept in last_assays(con).items() if name in present}
        unjudged = [draft.name for draft in drafts if draft.name not in judged
                    or judged[draft.name][2] != assay_seal.digest(draft.read_bytes())
                    or any(stamp(note) > judged[draft.name][0] for note in notes)]
        failed = sum(1 for _, verdict, _ in judged.values() if verdict == "fail")
        said.lines.append(("assay", f"{len(judged)} of {plural(len(drafts), 'draft')} judged, {failed} failed"
                           + (f"; not judged since it or the notes changed: {', '.join(unjudged)}" if unjudged else "")))
        if unjudged:
            said.need("assay", "to judge the drafts against the notes")
        proofed = ws.data / "proof.csv"
        said.lines.append(("proof", f"last written {stamp(proofed)}" if proofed.is_file() else "never run"))
        if not proofed.is_file() or any(stamp(draft) > stamp(proofed) for draft in drafts):
            said.need("proof", "to proof the drafts' citations, references and cross-references")
    if states[TO_IMPORT]:
        url, key = states[TO_IMPORT][0]
        said.need(f"import-file PATH --key {key or 'KEY'}",
                  f"with PATH the file {url} names ({len(states[TO_IMPORT])} to import)")
    if check and not check[1].get("judged") and check[1].get("not judged: no_source_key") and not any(
            check[1].get(f"not judged: {waiting}") for waiting in WAITING):
        # Nothing to step through beside a source, and lines that cite none: what's missing is a citation, so that's
        # the step. Notes with nothing to judge, as prose alone, need none, as `check` says.
        said.advise(f"nothing in the notes was judged against a source when `check` last ran. Cite the source of each "
                    f"line with a figure or a quotation, with {citations.FORMAT}; then run `{identity.SLUG} check`")
    if check and check[1].get("failed"):
        code = check[1].get(research.CODE_FAILED, 0)
        said.need("review", "to step through what `check` failed beside its source" + (
            f"; {plural(code, 'figure')} failed against a code repository's page alone: {research.OWN_ADVICE}" if code else ""))
    if states[PDF_UNREAD]:
        said.need("fetch --reread", ("to read the " if shutil.which("pdftotext") else "after installing pdftotext, to read the ")
                  + f"{len(states[PDF_UNREAD])} PDF stored; one that still has none is a scan: load its text with "
                  f"`{identity.SLUG} import-text URL PAGE`")
    if gather or states[FAILED]:
        load(said, states)
    if drafts and failed:
        # Nothing out of date isn't all clear while a draft's last assay failed.
        said.need("assay --all", f"to read again what failed in {plural(failed, 'draft')}: fix the draft or the notes")


def load(said: Report, states: dict[str, list[tuple[str, str]]]) -> None:
    """Say how to get text for the first cited source with none: try a failed fetch again, or load a saved page."""
    gather = states[MADE_UP] + states[REFUSED] + states[BLOCKED] + states[NO_TEXT]
    others = len(gather) + len(states[FAILED]) - 1
    more = f"; {others} more have no text" if others > 0 else ""
    if gather:
        said.need(f"import-text {gather[0][0]} PAGE", f"with PAGE the page saved from your browser (HTML, PDF or text){more}")
    else:
        said.need("fetch --retry-failed", f"to try again the {len(states[FAILED])} that failed, or load a saved page with "
                  f"`{identity.SLUG} import-text URL PAGE`")


def last_check(con: sqlite3.Connection) -> tuple[str, dict[str, int], dict[str, str]] | None:
    """When `check` last ran, its counts and the digests of what it read, or None when it hasn't kept any."""
    if not (table(con, "runs") and table(con, "run_counts")):
        return None
    run = con.execute("SELECT id, ran_at FROM runs WHERE command='check' AND id IN (SELECT run FROM run_counts) "
                      "ORDER BY id DESC LIMIT 1").fetchone()
    if not run:
        return None
    kept = dict(con.execute("SELECT measure, value FROM run_counts WHERE run=?", (run[0],)).fetchall())
    digests = {measure: kept.pop(measure) for measure in record.DIGESTS if measure in kept}
    return run[1], {measure: int(value) for measure, value in kept.items() if value.isdigit()}, digests


def last_uncounted_check(con: sqlite3.Connection) -> str:
    """When `check` last ran without its counts kept (by an older version, or a run stopped before it kept them), or ""
    when it never ran."""
    found = rows(con, "runs", "SELECT ran_at FROM runs WHERE command='check' ORDER BY id DESC LIMIT 1")
    return str(found[0][0]) if found else ""


def last_assays(con: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    """When each draft was last judged, its verdict, and the digest of the draft judged."""
    found: dict[str, tuple[str, str, str]] = {}
    for draft, verdict, at, parts in rows(con, "assay_verdicts", "SELECT draft, verdict, judged_at, parts FROM "
                                          "assay_verdicts ORDER BY judged_at, rowid"):
        try:
            digest = str(json.loads(parts).get("draft", ""))
        except (ValueError, AttributeError):
            digest = ""
        found[draft] = (at, verdict, digest)
    return found


def next_step(ws: Workspace) -> str:
    """The command `status` would say to run next, or "" when it can't tell."""
    try:
        return report(ws).next_
    except sqlite3.Error:
        return ""


def run(args: argparse.Namespace, ws: Workspace) -> int:
    try:
        said = report(ws)
    except sqlite3.Error as problem:
        print(f"{ws.database_path} can't be read ({problem}). If a command was stopped while writing, run any command "
              f"that writes, such as `{identity.SLUG} sources`, to finish its work; otherwise restore the file from a "
              "copy.", file=sys.stderr)
        return 1
    width = max(len(name) for name, _ in said.lines)
    for name, line in said.lines:
        print(f"{name:<{width}}  {line}")
    print(f"Next: {said.next_ or 'nothing is out of date.'}")
    return 0
