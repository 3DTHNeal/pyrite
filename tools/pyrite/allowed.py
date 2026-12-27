"""What you allowed: findings the assay lists under Worth a look that you read and said are fine, each with your reason.

A warning blocks nothing, but it's raised at every check, so one you've dealt with goes on asking. Allowing one takes it
out of Worth a look and lists it under Allowed by you, with your reason. It changes no verdict: a finding that blocks a
draft can't be allowed here, only cleared, by a line you confirm as honest, a fact, or a term you approve.

They're kept in data/allowed-findings.json. A finding is matched word for word, so a line that's changed is asked about
again. Only the source lines quoted beside a number may change, since what you allowed is the draft's line (#915). One
that quotes the line it's about holds for that line in every draft. Any other, such as a letter that runs long, says
nothing about which words it was, so it holds for the one draft.
"""
import json
import re
import threading
from pathlib import Path
from typing import Any

from . import settings, store
from .forms import one_line

EVENT, STOPPED = "finding_allowed", "finding_unallowed"
MAX_REASON = 300
CUT = 120
LINE_WORDS = 8
# Where a finding quotes the draft, as repr() writes it: "in 'the line'" or ": 'the line'". The title or count it's about
# comes before, after a comma, and what your sources say after.
_QUOTE = re.compile(r"""(?:\bin|:) (?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")(?!\w)""")
# What a finding about a number says before the source lines it quotes: which number, in which line, and what's wrong with it.
_QUOTED = r"""(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
_OF_A_NUMBER = re.compile(rf"""[A-Z][a-z]+(?: letter)? (?:gives|counts) .{{1,300}}? in {_QUOTED}, but your sources give [^:'"]{{1,300}}: (?={_QUOTED})""")
_lock = threading.Lock()


def _path() -> Path:
    return store.ROOT / "data" / "allowed-findings.json"


_read: tuple[Any, list[dict[str, Any]]] | None = None


def rows() -> list[dict[str, Any]]:
    """Every finding allowed, oldest first, with those you've since stopped allowing. A file that isn't there or won't
    read counts as none, so they're asked about again. It's read again only once it changes, since every job asks."""
    global _read
    try:
        stat = _path().stat()
        key = (str(_path()), stat.st_mtime_ns, stat.st_size)
        if _read is None or _read[0] != key:
            _read = key, [row for row in _on_file() if _whole(row)]
        return _read[1]
    except (OSError, ValueError):
        return []


def _on_file() -> list[Any]:
    """What the file lists, as it is. ValueError when it's there and isn't such a list, which a save must not replace."""
    path = _path()
    try:
        found = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise ValueError(f"data/{path.name} won't read ({err}), so nothing was saved. Fix it, or move it away to start again.") from None
    if not isinstance(found, dict) or not isinstance(found.get("allowed"), list):
        raise ValueError(f"data/{path.name} isn't as Pyrite writes it, so nothing was saved. Fix it, or move it away to start again.")
    return found["allowed"]


def _whole(row: Any) -> bool:
    return (isinstance(row, dict) and all(isinstance(row.get(key), str) and row[key] for key in ("finding", "reason", "at"))
            and isinstance(row.get("job"), int) and isinstance(row.get("everywhere"), bool)
            and isinstance(row.get("stopped", ""), str))


def _save(kept: list[Any]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    settings._write(path, json.dumps({"allowed": kept}, indent=2, ensure_ascii=False) + "\n")


def quotes_line(finding: str) -> bool:
    """Whether a finding quotes the whole line it's about, so allowing it says which words were allowed. The assay cuts a
    long line at CUT characters or more, and what comes after isn't said, so a quote that long doesn't count."""
    quotes = [single or double for single, double in _QUOTE.findall(finding)]
    line = next((quote for quote in quotes if len(quote.split()) > 3), "")  # A few words are a term or a file's name.
    # Nor does a short line, such as "Reported at VP level", which says too little to tell one role from another.
    return len(line.split()) >= LINE_WORDS and len(line) < CUT


def _matter(finding: str) -> str:
    """A finding as it's matched: whole, or, for one about a number, up to the source lines it quotes."""
    found = _OF_A_NUMBER.match(finding)
    return found.group(0) if found else finding


def _holds(row: dict[str, Any], job_id: int | None, finding: str, when: str | None = None, since: str = "") -> bool:
    """Whether a row allows a finding for a job, now or at the time given. One from before the job was found, `since`, is
    of another job that had its number: after a lost disk, this file can be newer than the database put back (#938)."""
    if _matter(row["finding"]) != _matter(finding) or not (row["everywhere"] or row["job"] == job_id and row["at"] >= since):
        return False
    stopped = row.get("stopped")
    return not stopped if when is None else row["at"] <= when and (not stopped or stopped > when)


def of_job(report: dict[str, Any], job) -> dict[str, Any]:
    """sort_out() for a job's row, as things stand now."""
    return sort_out(report, job["id"], since=job["first_seen"])


def sort_out(report: dict[str, Any], job_id: int | None, sent: str | None = None, since: str | None = "") -> dict[str, Any]:
    """A check's report with the findings you allowed for this job moved out of its warnings, and its documents', into
    "allowed", each as {"finding", "reason", "at", "everywhere"}. The report as saved keeps every warning, so taking an
    allowance back shows its finding again at once. Errors are never touched. `sent` is when a job was applied to: what
    was sent is a record, so it keeps what was allowed then, whatever you allow or stop since. `since` is when the job was
    found."""
    if not report.get("warnings"):
        return report
    listed = rows()
    held = {finding: row for finding in report["warnings"] for row in listed if _holds(row, job_id, finding, sent, since or "")}
    if not held:
        return report

    def left(found: list[str]) -> list[str]:
        return [finding for finding in found if finding not in held]
    out = {**report, "warnings": left(report["warnings"]),
           "allowed": [{"finding": finding, **{key: row[key] for key in ("reason", "at", "everywhere")}} for finding, row in held.items()]}
    if isinstance(report.get("documents"), dict):
        out["documents"] = {name: {**found, "warnings": left(found.get("warnings") or [])} for name, found in report["documents"].items()}
    return out


def why(raw: Any) -> str:
    """The reason given, which is asked for every time: what you'd want to read when the finding comes up later."""
    reason = one_line(raw, "The reason")
    if any(0xD800 <= ord(ch) < 0xE000 for ch in reason):
        raise ValueError("The reason has half a character in it. Type it again.")
    if not reason:
        raise ValueError("Say why it's fine, in a few words, so you can see later why it was allowed.")
    if len(reason) > MAX_REASON:
        raise ValueError(f"Keep the reason under {MAX_REASON} characters.")
    return reason


def allow(job_id: int, finding: str, reason: Any) -> dict[str, Any]:
    """Keep a finding as allowed, in place of the same one allowed before. The caller has checked that the job has it."""
    row = {"finding": finding, "reason": why(reason), "at": store.now(), "job": job_id, "everywhere": quotes_line(finding)}
    with _lock:
        _save([*_stopped(job_id, finding)[0], row])
    return row


def stop(job_id: int, finding: str) -> bool:
    """Ask about a finding again. False when it wasn't allowed for this job."""
    with _lock:
        kept, any_held = _stopped(job_id, finding)
        if any_held:
            _save(kept)
    return any_held


def _stopped(job_id: int, finding: str) -> tuple[list[Any], bool]:
    """The file's rows with those that hold for this finding now marked as stopped, and whether any did."""
    kept = _on_file()
    held = [row for row in kept if _whole(row) and _holds(row, job_id, finding)]
    now = store.now()
    return [{**row, "stopped": now} if row in held else row for row in kept], bool(held)
