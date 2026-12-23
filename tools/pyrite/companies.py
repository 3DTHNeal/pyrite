"""Companies: the employers interested in you, the ones you're interested in, and what's been done at each.

- **Their interest** is only what you logged: a sign, such as a recruiter who keeps in touch, or a rejection that came
  with "keep applying". Pyrite never guesses it, since an interview or a kind letter says less than it seems to.
- **Yours** is your own word, a tick, or without one, how often you've applied: `ENOUGH_SENT` applications or more. The
  tick wins either way, so unticking a company you've applied to often takes it off the list.

A company is an employer's name by outcomes.company_key, so "Acme, Inc." and "ACME" are one. It needs no posting here: a
recruiter can call before Pyrite has seen one.

Neither interest moves a job or changes its score. A sign, and a tick, each add `interest_points` under [freshness] to
the priority of that employer's other openings (signals.py). An employer that gave a sign isn't held to have turned you
down either, nor to your limit on applications at one company, since it asked for more. Applying often adds nothing:
that would push you towards wherever you've already applied most.
"""
import re
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from . import store
from .outcomes import company_key

# What each kind of sign says, as a sentence whose subject is the employer.
ENCOURAGED = "encouraged"
SIGNS = {ENCOURAGED: "Encouraged you to keep applying", "recruiter": "A recruiter got in touch",
         "invited": "Suggested a job to you", "referred": "Someone there is referring you", "other": "Another sign"}
# Applications to one employer that say you're interested in it without a tick: one says you wanted that job.
ENOUGH_SENT = 2
INTEREST_POINTS = 10
MAX_NAME = 200
MAX_NOTE = 2000
WAITING = ("shortlisted", "needs_fix", "ready", "applied", "responded", "interviewing", "offer")


def interest_points(cfg: dict[str, Any]) -> int:
    return int((cfg.get("freshness") or {}).get("interest_points", INTEREST_POINTS))


# ---- What's on record ----

def said(conn) -> dict[str, dict[str, Any]]:
    """Each company you've said anything about, by key: its name, your own word in `you` (True, False or None) and the
    signs it gave, newest first."""
    found = {row["key"]: {"name": row["name"], "you": None if row["you"] is None else bool(row["you"]), "signs": []}
             for row in conn.execute("SELECT * FROM companies")}
    for row in conn.execute("SELECT * FROM company_signs WHERE removed_at IS NULL ORDER BY day DESC, id DESC"):
        found[row["key"]]["signs"].append({key: row[key] for key in ("id", "day", "kind", "note", "job_id")}
                                          | {"label": SIGNS.get(row["kind"], SIGNS["other"])})
    return found


def keen(conn) -> frozenset[str]:
    """The employers that gave a sign they're interested in you."""
    return frozenset(row[0] for row in conn.execute("SELECT DISTINCT key FROM company_signs WHERE removed_at IS NULL"))


def ticked(conn) -> frozenset[str]:
    """The employers you said you're interested in, in so many words."""
    return frozenset(row[0] for row in conn.execute("SELECT key FROM companies WHERE you = 1"))


def encouraged(conn) -> set[int]:
    """The jobs whose rejection came with encouragement to apply again."""
    return {row[0] for row in conn.execute(
        "SELECT job_id FROM company_signs WHERE kind = ? AND removed_at IS NULL AND job_id IS NOT NULL", (ENCOURAGED,))}


# ---- What you say ----

def _named(raw: Any) -> tuple[str, str]:
    """A company's name as given, tidied, and its key."""
    if not isinstance(raw, str):
        raise ValueError("Say which company.")
    name = " ".join(raw.split())
    key = company_key(name)
    if not key:
        raise ValueError("Give the company's name.")
    if len(name) > MAX_NAME:
        raise ValueError(f"A company's name can be at most {MAX_NAME} characters.")
    return name, key


def _day(raw: Any) -> str:
    """The day a sign came, today when none is given."""
    from . import tracking  # Here, since tracking takes a company's interest along when its name is corrected.

    today = datetime.now().astimezone().date()
    if raw in (None, ""):
        return today.isoformat()
    try:
        if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            raise ValueError
        day = date.fromisoformat(raw)
    except ValueError:
        raise ValueError("The day isn't a date. Give it as YYYY-MM-DD.") from None
    if day > today:
        raise ValueError("That day hasn't come yet. Log it once it has.")
    if day < (oldest := tracking.oldest_day(today)):
        raise ValueError(f"That day is more than five years ago. The earliest it takes is {oldest.isoformat()}.")
    return day.isoformat()


def _on_record(conn, name: str, key: str) -> None:
    conn.execute("INSERT INTO companies (key, name) VALUES (?, ?) ON CONFLICT (key) DO NOTHING", (key, name))


def set_you(conn, company: Any, value: Any) -> None:
    """Your own word on a company: interested, not, or with None, neither, which leaves it to how often you've applied."""
    if value is not None and not isinstance(value, bool):
        raise ValueError("Say whether you're interested.")
    name, key = _named(company)
    _on_record(conn, name, key)
    conn.execute("UPDATE companies SET you = ?, you_at = ? WHERE key = ?", (None if value is None else int(value), store.now(), key))


def add_sign(conn, company: Any, kind: Any, day: Any = "", note: Any = "", job_id: Any = None, event_id: int | None = None) -> int:
    """Log a sign that an employer is interested in you. `job_id` is the job it came with, if any."""
    name, key = _named(company)
    if not isinstance(kind, str) or kind not in SIGNS:
        raise ValueError("Say what they did, from the list.")
    if not isinstance(note or "", str):
        raise ValueError("The note should be text.")
    note = (note or "").strip()
    if len(note) > MAX_NOTE:
        raise ValueError(f"The note can be at most {MAX_NOTE:,} characters, and that's {len(note):,}, so nothing was saved.")
    when = _day(day)
    if job_id is not None:
        if not isinstance(job_id, int) or isinstance(job_id, bool):
            raise ValueError("Say which job it came with by its number.")
        try:
            store.get_job(conn, job_id)
        except store.JobNotFound as err:
            raise ValueError(str(err)) from None
    _on_record(conn, name, key)
    return conn.execute("INSERT INTO company_signs (key, day, kind, note, job_id, event_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (key, when, kind, note, job_id, event_id, store.now())).lastrowid


def encourage(conn, job_id: int, note: str = "", event_id: int | None = None) -> None:
    """Log that a job's rejection came with encouragement to apply again, once for a job however often it's pressed."""
    if job_id not in encouraged(conn):
        add_sign(conn, store.get_job(conn, job_id)["company"], ENCOURAGED, note=note, job_id=job_id, event_id=event_id)


def _sign(conn, raw: Any, removed: bool) -> None:
    if not isinstance(raw, int) or isinstance(raw, bool):
        raise ValueError("Say which one.")
    done = conn.execute(f"UPDATE company_signs SET removed_at = ? WHERE id = ? AND removed_at IS {'NULL' if removed else 'NOT NULL'}",
                        (store.now() if removed else None, raw))
    if not done.rowcount:
        raise ValueError("That one was already taken off." if removed else "That one is already there.")


def act(conn, body: dict[str, Any]) -> dict[str, Any]:
    """One thing you say about a company on the dashboard. Answers what was done."""
    action = body.get("action")
    if action == "you":
        set_you(conn, body.get("company"), body.get("value"))
        return {"ok": True, "key": _named(body.get("company"))[1]}
    if action == "sign":
        sign = add_sign(conn, body.get("company"), body.get("kind"), body.get("day"), body.get("note"), body.get("job"))
        return {"ok": True, "key": _named(body.get("company"))[1], "id": sign}
    if action in ("remove_sign", "restore_sign"):
        _sign(conn, body.get("id"), action == "remove_sign")
        return {"ok": True}
    raise ValueError(f"Unknown action {action!r}")


def renamed(conn, was: str, now: str) -> None:
    """Take what's on record for a company to its corrected name, once no other job has the old one. What's on record
    under the new name already is kept, with your word there first."""
    old, new = company_key(was), company_key(now)
    if old == new or not old or not new or any(company_key(row[0]) == old for row in conn.execute("SELECT DISTINCT company FROM jobs")):
        return
    row = conn.execute("SELECT * FROM companies WHERE key = ?", (old,)).fetchone()
    if row is None:
        return
    _on_record(conn, now, new)
    conn.execute("UPDATE companies SET you = ?, you_at = ? WHERE key = ? AND you IS NULL", (row["you"], row["you_at"], new))
    conn.execute("UPDATE company_signs SET key = ? WHERE key = ?", (new, old))
    conn.execute("DELETE FROM companies WHERE key = ?", (old,))


# ---- What the page shows ----

def _name(jobs: list[dict[str, Any]], given: str) -> str:
    """What to call a company: as most of its jobs write it, the shortest of those that tie, or else as you wrote it."""
    names = Counter(" ".join(job["company"].split()) for job in jobs)
    return min(names, key=lambda name: (-names[name], len(name), name)) if names else given


def _last(jobs: list[dict[str, Any]], signs: list[dict[str, Any]]) -> str:
    """The last day anything passed between you: an application, an answer to one or a sign. Empty when nothing has."""
    stamps = [job[key] for job in jobs if job["applied_at"]
              for key in ("applied_at", "response_at", "interview_at", "offer_at", "closed_out_at") if job[key]]
    days = [store.local_day(stamp).isoformat() for stamp in stamps] + [sign["day"] for sign in signs]
    return max(days, default="")


def _one(key: str, jobs: list[dict[str, Any]], word: dict[str, Any] | None, booked: set[int]) -> dict[str, Any]:
    word = word or {"name": "", "you": None, "signs": []}
    sent = [job for job in jobs if job["applied_at"]]
    new = [job for job in jobs if job["status"] == "new" and not job["applied_at"] and not job["posting_closed_at"]]
    return {
        "key": key, "name": _name(jobs, word["name"]), "jobs": len(jobs), "sent": len(sent),
        "in_play": sum(job["status"] in WAITING for job in jobs), "new": len(new),
        "unseen": sum(not job.get("seen") for job in new),
        "interviews": sum(bool(job["interview_at"]) or job["id"] in booked for job in sent),
        "signs": word["signs"], "they_want": bool(word["signs"]),
        "you_said": word["you"], "you_want": word["you"] if word["you"] is not None else len(sent) >= ENOUGH_SENT,
        "last": _last(jobs, word["signs"]),
    }


def view(conn, jobs: Iterable[dict[str, Any]], sources: Iterable[dict[str, Any]], by_hand: Iterable[Any]) -> list[dict[str, Any]]:
    """Every company with a job here, or that either of you is interested in, those you've applied to most first. Each
    says whether a board of its is watched, since without one nothing new shows, or the page you check by hand.
    `jobs` are the page's own, with what you've looked at in `seen`."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for job in jobs:
        grouped.setdefault(company_key(job["company"]), []).append(job)
    words = said(conn)
    booked = {row[0] for row in conn.execute("SELECT DISTINCT job_id FROM rounds")}
    watched = {company_key(row["company"]) for row in sources if row["company"] and not row["source_key"].startswith("inbox:")}
    pages = {company_key(entry["name"]): entry.get("url") for entry in by_hand if isinstance(entry, dict) and isinstance(entry.get("name"), str)}
    keys = [*grouped, *(key for key, word in words.items() if key not in grouped and (word["you"] or word["signs"]))]
    found = [{**_one(key, grouped.get(key, []), words.get(key), booked), "watched": key in watched, "by_hand": pages.get(key) or ""}
             for key in keys if key]
    return sorted(found, key=lambda c: (-c["sent"], not c["they_want"], not c["you_want"], -c["new"], c["name"].casefold()))


def of_job(conn, job) -> dict[str, Any] | None:
    """The company of one job, as view() has it, for the job's panel. None for a name with no letters or digits."""
    key = company_key(job["company"])
    if not key:
        return None
    columns = "id, company, status, applied_at, response_at, interview_at, offer_at, closed_out_at, posting_closed_at"
    jobs = [dict(row) for row in conn.execute(f"SELECT {columns} FROM jobs") if company_key(row["company"]) == key]
    booked = {row[0] for row in conn.execute("SELECT DISTINCT job_id FROM rounds")}
    return _one(key, jobs, said(conn).get(key), booked)
