"""Your applications as a spreadsheet, to keep or to work on outside Pyrite: each one you sent, with its dates, where it
stands and what came of it, for the days you choose. It only reads the database, and leaves out the score, the notes and
every posting you didn't apply to.

It's a CSV file, which any spreadsheet opens. It starts with a byte-order mark, without which Excel reads an accented name
as two wrong letters, and each cell goes through util.sheet_cell(), since an employer's name or a title came from a
stranger and a spreadsheet would run one that starts as a formula does."""
import csv
import io
from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import Any

from . import companies, interviews, store, util, words
from .secondcopy import _holds

COLUMNS = ("Employer", "Position", "Location", "Applied", "Status", "Outcome", "Reply recorded", "First interview", "Offer", "Closed", "Link")
# The day you recorded each (companies.day_came), but for the interview, which has a day of its own: its earliest round's (#713).
DATES = ("response_at", "offer_at", "closed_out_at")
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


def outcome(job: Any, interviewed: bool) -> str:
    """What came of an application that has ended, with how far it got, or "" for one still open. `interviewed` is
    whether it got you an interview that wasn't called off."""
    status = job["status"]
    if status == "accepted":
        return "Took the offer"
    if status == "closed":
        return "The posting closed"
    if status == "passed":
        return "You passed on it"
    if status not in ENDED:
        return ""
    reached = ("an offer" if job["offer_at"] else "an interview" if interviewed
               else "a reply" if job["response_at"] and status != "rejected" else "")  # A rejection is itself the reply.
    if reached:
        return f"{ENDED[status]} after {reached}"
    return {"rejected": "Turned down before an interview", "ghosted": "No reply"}.get(status, ENDED[status])


def rows(conn, start: date | None = None, end: date | None = None) -> list[dict[str, str]]:
    """Each application sent from `start` to `end`, both included, by the day it was here, oldest first."""
    found = []
    talked, first_round = interviews.interviewed(conn) - interviews.none_held(conn), interviews.interview_days(conn, booked=True)
    for job in conn.execute(f"SELECT * FROM jobs WHERE {store.SENT} ORDER BY applied_at, id"):
        applied = store.day_applied(job)
        if (start and applied < start) or (end and applied > end):
            continue
        reply, offer, closed = (str(companies.day_came(job, key) or "") for key in DATES)
        if not interviews.closing_known(job):
            closed = ""
        values = (job["company"], job["title"], job["location"], applied.isoformat(), words.status_name(job["status"]),
                  outcome(job, job["id"] in talked), reply, first_round.get(job["id"], ""), offer, closed, job["url"])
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


def save(name: str, text: str) -> Path:
    """Write a spreadsheet to a new file, and return its path. A file that's there may have your own notes in it, and the
    workspace's folders and Pyrite's own aren't places for one, so each of those raises ValueError and writes nothing."""
    try:
        path = Path(name).expanduser()
        in_code = _holds(store.CODE_ROOT, path)
        inside = next((folder for folder in ("profile", "data", "applications") if _holds(store.ROOT / folder, path)), "")
        is_folder = path.is_dir()
    except (OSError, RuntimeError) as err:  # A name too long for the disk, a loop of links, or a ~name with no home.
        raise ValueError(f"{name[:200]} couldn't be written: {getattr(err, 'strerror', None) or err}.") from err
    if in_code:
        raise ValueError(f"{path} is inside Pyrite's own folder, which is public code. Give a path outside it.")
    if inside:
        raise ValueError(f"{path} is in your workspace's {inside} folder, which Pyrite reads. Give a path outside it.")
    if is_folder:
        raise ValueError(f"{path} is a folder. Give another name, for a new file.")
    begun = False
    try:
        with path.open("x", encoding="utf-8-sig", newline="") as file:
            begun = True
            file.write(text)
    except FileExistsError:
        raise ValueError(f"{path} is there already, and Pyrite won't write over it. Give another name.") from None
    except OSError as err:
        if begun:  # Half a file, which would refuse the next try.
            with suppress(OSError):
                path.unlink()
        raise ValueError(f"{path} couldn't be written: {err.strerror or err}.") from err
    return path
