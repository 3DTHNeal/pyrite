"""Blocked words: the terms the assay blocked as "not in your approved sources", gathered across every draft.

A job keeps only its latest check result, and the daily run's retries overwrite it, so a term blocked on the first
try and written around on the second would leave no trace. Each finish logs the terms it blocked as an event instead,
and this reads those events back, a row a term. A term leaves the list once the sources hold it (approved, or written
into the fact bank) or once the person says to leave it blocked. Approving one goes through the Profile tab's save,
which asks for a code as Skills and terms does. Leaving one blocked changes no file the assay reads.
"""
import json
import re
from typing import Any

from . import checks, store

EVENT = "terms_blocked"
APPROVED = "term_approved"
# A finding that lists terms no source has, each of which approving can clear.
_NAMES_TERMS = re.compile(r" (?:names terms not in your approved sources|repeats terms from the posting that aren't in your approved sources): ")
LEFT_KEY = "blocked_terms_left"
MAX_TERM = 80


def record(conn, job_id: int, report: dict[str, Any]) -> None:
    """Log the terms a check blocked, if it blocked any and they aren't what this job's last block named, so checking
    the same draft again doesn't count twice. The caller commits."""
    terms = report.get("blocked_terms") or []
    if not terms:
        return
    detail = ", ".join(terms)
    last = conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ? ORDER BY id DESC LIMIT 1",
                        (job_id, EVENT)).fetchone()
    if last is None or last["detail"] != detail:
        store.log_event(conn, job_id, EVENT, detail)


def _key(term: str) -> str:
    return term.strip().lower()


def _term(raw) -> str:
    term = raw.strip() if isinstance(raw, str) else ""
    if not term or len(term) > MAX_TERM or any(ch in term for ch in ",\r\n"):
        raise ValueError("Name one blocked term.")
    return term


def approve(text: str, terms: list[str]) -> str:
    """approved-terms.txt with each term on a line of its own at the end, in the file's own line endings."""
    if not terms:
        return text
    eol = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith("\n"):
        text += eol
    return text + "".join(term + eol for term in dict.fromkeys(terms))


def asked(result: dict[str, Any] | None) -> dict[str, list[str]]:
    """The terms a check's findings ask about, the ones that block and the ones only worth a look, in order, each with
    the lines it's on, or none when that can't be said. The terms are those the check noted (checks.note_terms), since a
    finding's text can hold more than their list."""
    result = result or {}
    where: dict[str, Any] = result.get("where") or {}
    findings = [finding for key in ("errors", "warnings") for finding in result.get(key) or [] if _NAMES_TERMS.search(finding)]
    terms: dict[str, list[str]] = {}
    for finding in findings:
        for term, lines in ((where.get(finding) or {}).get("values") or {}).items():
            terms.setdefault(term, []).extend(line["text"] for line in lines or [])
    return terms


def approve_noted(text: str, term: str, note: str) -> str:
    """approved-terms.txt with one term under a note of why, which the assay leaves out as it does any # line. A blank
    line on each side keeps the note to that term, where the Skills and terms section shows it."""
    eol = "\r\n" if "\r\n" in text else "\n"
    gap = "" if not text or text.endswith(eol * 2) else eol if text.endswith("\n") else eol * 2
    return f"{text}{gap}# {note}{eol}{term}{eol}{eol}"


def left(conn) -> list[str]:
    """The terms the person said to leave blocked, lowercased."""
    try:
        found = json.loads(store.get_meta(conn, LEFT_KEY) or "[]")
    except json.JSONDecodeError:
        return []
    return sorted({item for item in found if isinstance(item, str)}) if isinstance(found, list) else []


def leave(conn, raw) -> None:
    """Leave a term blocked: it stops being listed, and drafts go on being blocked for it."""
    keys = set(left(conn)) | {_key(_term(raw))}
    store.set_meta(conn, LEFT_KEY, json.dumps(sorted(keys)))
    conn.commit()


def ask_again(conn, raw) -> None:
    """List a term that was left blocked again."""
    keys = set(left(conn)) - {_key(_term(raw))}
    store.set_meta(conn, LEFT_KEY, json.dumps(sorted(keys)))
    conn.commit()


def inbox(conn, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """A row a term still blocked: the term as drafts wrote it most often, how many times it was blocked, the jobs it
    was blocked in (most recent first) and when it was last blocked. The terms blocked most often come first."""
    rows = conn.execute("SELECT e.job_id, e.ts, e.detail, j.company, j.title FROM events e JOIN jobs j ON j.id = e.job_id "
                        "WHERE e.kind = ? ORDER BY e.id", (EVENT,)).fetchall()
    if not rows:
        return []
    hidden = set(left(conn))
    with checks.judged_in(store.ROOT):
        known = checks.known_terms(cfg) if cfg.get("guard") and not store.guard_problems(cfg) else None
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        for term in (part.strip() for part in str(row["detail"] or "").split(",")):
            key = _key(term)
            if not key or key in hidden:
                continue
            entry = found.setdefault(key, {"spellings": {}, "times": 0, "jobs": {}, "last": ""})
            entry["spellings"][term] = entry["spellings"].get(term, 0) + 1
            entry["times"] += 1
            entry["last"] = max(entry["last"], row["ts"])
            entry["jobs"].pop(row["job_id"], None)  # Re-added below, so the dict keeps the latest order.
            entry["jobs"][row["job_id"]] = {"id": row["job_id"], "company": row["company"], "title": row["title"]}
    out = []
    for entry in found.values():
        term = max(entry["spellings"], key=lambda spelled: (entry["spellings"][spelled], spelled))
        if known is not None and not checks.still_blocked(term, known):
            continue
        out.append({"term": term, "times": entry["times"], "jobs": list(reversed(entry["jobs"].values())),
                    "last": entry["last"]})
    out.sort(key=lambda row: (-row["times"], -len(row["jobs"]), row["term"].lower()))
    return out
