"""Your applications as a spreadsheet, to keep or to work on outside Pyrite: each one you sent, with its dates, where it
stands and what came of it, for the days you choose. It only reads the database, and leaves out the score, the notes and
every posting you didn't apply to.

It's a CSV file, which any spreadsheet opens. It starts with a byte-order mark, without which Excel reads an accented name
as two wrong letters, and each cell goes through util.sheet_cell(), since an employer's name or a title came from a
stranger and a spreadsheet would run one that starts as a formula does."""
import csv
import io
from datetime import date
from typing import Any

from . import score, util, words

COLUMNS = ("Employer", "Position", "Location", "Applied", "Status", "Outcome", "Reply recorded", "First interview", "Offer", "Closed", "Link")
# The day you recorded each, but for the interview, which has a day of its own: its earliest round's (#713).
DATES = ("response_at", "first_round", "offer_at", "closed_out_at")
ENDED = {"rejected": "Turned down", "ghosted": "Nothing more", "withdrawn": "You withdrew"}


def days(start: Any, end: Any) -> tuple[date | None, date | None]:
    """The first and last day chosen, as YYYY-MM-DD each, either left empty for no limit. Raises ValueError."""
    found: list[date | None] = []
    for raw in (start, end):
        text = str(raw or "").strip()
        try:
            found.append(date.fromisoformat(text) if text else None)
        except ValueError:
            raise ValueError(f"{text[:40]} isn't a date. Give it as YYYY-MM-DD.") from None
    first, last = found
    if first and last and first > last:
        raise ValueError("The first day is after the last.")
    return first, last


def outcome(job: Any) -> str:
    """What came of an application that has ended, with how far it got, or "" for one still open."""
    status = job["status"]
    if status == "accepted":
        return "Took the offer"
    if status == "closed":
        return "The posting closed"
    if status == "passed":
        return "You passed on it"
    if status not in ENDED:
        return ""
    reached = ("an offer" if job["offer_at"] else "an interview" if job["interview_at"]
               else "a reply" if job["response_at"] and status != "rejected" else "")  # A rejection is itself the reply.
    if reached:
        return f"{ENDED[status]} after {reached}"
    return {"rejected": "Turned down before an interview", "ghosted": "No reply"}.get(status, ENDED[status])


def rows(conn, start: date | None = None, end: date | None = None) -> list[dict[str, str]]:
    """Each application sent from `start` to `end`, both included, by the day it was here, oldest first."""
    found = []
    for job in conn.execute("SELECT *, (SELECT MIN(substr(at, 1, 10)) FROM rounds WHERE job_id = jobs.id) AS first_round "
                            "FROM jobs WHERE applied_at IS NOT NULL ORDER BY applied_at, id"):
        applied = score.parse_date(job["applied_at"])
        if applied is None or (start and applied < start) or (end and applied > end):
            continue
        reply, interview, offer, closed = (str(score.parse_date(job[key]) or "") for key in DATES)
        values = (job["company"], job["title"], job["location"], applied.isoformat(), words.status_name(job["status"]),
                  outcome(job), reply, interview, offer, closed, job["url"])
        found.append({name: " ".join(str(value or "").split()) for name, value in zip(COLUMNS, values, strict=True)})
    return found


def csv_text(conn, start: date | None = None, end: date | None = None) -> str:
    return as_csv(rows(conn, start, end))


def as_csv(found: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    writer.writerows([[util.sheet_cell(value) for value in row.values()] for row in found])
    return out.getvalue()
