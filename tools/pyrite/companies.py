"""Companies: the employers interested in you, the ones you're interested in, and what's been done at each.

- **Their interest** is only what you logged: a sign, such as a recruiter who keeps in touch, or a rejection that came
  with "keep applying". Pyrite never guesses it, since an interview or a kind letter says less than it seems to.
- **Yours** is your own word, a tick, or without one, how often you've applied: `ENOUGH_SENT` applications or more. The
  tick wins either way, so unticking a company you've applied to often takes it off the list.

A company is an employer's name by outcomes.company_key, so "Acme, Inc." and "ACME" are one. It needs no posting here: a
recruiter can call before Pyrite has seen one.

Neither interest moves a job or changes its score. A sign, and a tick, each add `interest_points` under [freshness] to
the priority of that employer's other openings (signals.py). A sign also answers for a rejection it came with or after,
and lifts your limit on applications at that company, since it asked for more. After SIGN_LASTS days a sign still shows
but does none of that. Applying often adds nothing: that would push you towards wherever you've already applied most.
"""
import re
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

from . import interviews, score, store, worksearch
from .outcomes import company_key

# What each kind of sign says, as a sentence whose subject is the employer.
ENCOURAGED = "encouraged"
SIGNS = {ENCOURAGED: "Encouraged you to keep applying", "recruiter": "A recruiter got in touch",
         "invited": "Suggested a job to you", "referred": "Someone there is referring you", "other": "Another sign"}
# Applications to one employer that say you're interested in it without a tick: one says you wanted that job.
ENOUGH_SENT = 2
INTEREST_POINTS = 10
# How long a sign counts towards what to do next, in days: a recruiter who called two years ago has moved on.
SIGN_LASTS = 365
MAX_NAME = 200
MAX_NOTE = 2000
ANSWERED = ("rejected", "accepted")  # Closed by a word between you.
# How far apart two stamps of one press can be.
SAME_PRESS = timedelta(seconds=5)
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


def _lately(day: date, today: date) -> bool:
    return (today - day).days <= SIGN_LASTS


def _latest_signs(conn) -> dict[str, date]:
    return {row[0]: date.fromisoformat(row[1]) for row in conn.execute(
        "SELECT key, MAX(day) FROM company_signs WHERE removed_at IS NULL GROUP BY key")}


def keen(conn, today: date) -> frozenset[str]:
    """The employers that gave a sign they're interested in you, in the last SIGN_LASTS days."""
    return frozenset(key for key, day in _latest_signs(conn).items() if _lately(day, today))


def unanswered(conn, turned_down: dict[str, list[date]]) -> dict[str, list[date]]:
    """Of the days each employer turned you down, those no sign of its interest came with or after. A rejection's day
    is in UTC and a sign's is yours, so the day after a sign counts as with it."""
    signs = _latest_signs(conn)
    left = {key: [day for day in days if key not in signs or day > signs[key] + timedelta(days=1)] for key, days in turned_down.items()}
    return {key: days for key, days in left.items() if days}


def ticked(conn) -> frozenset[str]:
    """The employers you said you're interested in, in so many words."""
    return frozenset(row[0] for row in conn.execute("SELECT key FROM companies WHERE you = 1"))


def encouraged(conn) -> set[int]:
    """The jobs whose latest rejection came with encouragement to apply again: logged with it, or by hand since. One
    reopened and turned down again without it isn't one."""
    return {row[0] for row in conn.execute(
        """SELECT s.job_id FROM company_signs AS s LEFT JOIN (
               SELECT job_id, MAX(id) AS id, MAX(ts) AS ts FROM events WHERE kind = 'rejected' GROUP BY job_id
           ) AS no ON no.job_id = s.job_id
           WHERE s.kind = ? AND s.removed_at IS NULL AND s.job_id IS NOT NULL
           AND (s.event_id = no.id OR (s.event_id IS NULL AND s.created_at >= COALESCE(no.ts, '')))""",
        (ENCOURAGED,))}


# ---- What you say ----

def _named(raw: Any) -> tuple[str, str]:
    """A company's name as given, tidied, and its key. A longer name than you'd type is cut, since a board can send one."""
    if not isinstance(raw, str):
        raise ValueError("Say which company.")
    name = " ".join(raw.split())
    key = company_key(name)
    if not key:
        raise ValueError("Give the company's name, with a letter or a digit in it.")
    return name[:MAX_NAME], key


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
    again = conn.execute("""SELECT id FROM company_signs WHERE key = ? AND day = ? AND kind = ? AND note = ? AND job_id IS ? AND event_id IS ?
                            AND removed_at IS NULL""", (key, when, kind, note, job_id, event_id)).fetchone()
    if again:
        return again[0]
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
    if done.rowcount:
        return
    if not conn.execute("SELECT 1 FROM company_signs WHERE id = ?", (raw,)).fetchone():
        raise ValueError("That sign is gone. The rejection it came with was undone.")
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


def renamed(conn, job_id: int, was: str, now: str) -> None:
    """Take what's on record for a job's company to its corrected name: the signs that came with that job, and the rest
    once no other job has the old name. What's on record under the new name already is kept, with your word there first."""
    old, new = company_key(was), company_key(now)
    if old == new or not old or not new:
        return
    if conn.execute("SELECT 1 FROM company_signs WHERE job_id = ? AND key = ?", (job_id, old)).fetchone():
        _on_record(conn, now, new)
        conn.execute("UPDATE company_signs SET key = ? WHERE job_id = ? AND key = ?", (new, job_id, old))
    if any(company_key(row[0]) == old for row in conn.execute("SELECT DISTINCT company FROM jobs")):
        return
    row = conn.execute("SELECT * FROM companies WHERE key = ?", (old,)).fetchone()
    if row is None:
        return
    _on_record(conn, now, new)
    conn.execute("UPDATE companies SET you = ?, you_at = ? WHERE key = ? AND you IS NULL", (row["you"], row["you_at"], new))
    conn.execute("UPDATE company_signs SET key = ? WHERE key = ?", (new, old))
    conn.execute("DELETE FROM companies WHERE key = ?", (old,))


# ---- What the page shows ----

def _names(jobs: list[dict[str, Any]], given: str) -> list[str]:
    """What to call a company, then the other ways it's written, for a search: as most of its jobs write it, the shortest
    of those that tie, or else as you wrote it."""
    names = Counter(" ".join(job["company"].split()) for job in jobs)
    return sorted(names, key=lambda name: (-names[name], len(name), name)) or [given]


def _touched(conn) -> tuple[set[int], dict[int, str]]:
    """The jobs with an interview, held or booked, and the last day each job had one that wasn't called off, or you reached out: the day the note
    names, as Work search has it, which may be before the day it was logged."""
    days: dict[int, str] = {}
    for job_id, ts, detail in conn.execute("SELECT job_id, ts, detail FROM events WHERE kind = ?", (store.REACHED_OUT,)):
        logged = store.local_day(ts)
        named = worksearch._outreach(detail, logged)
        days[job_id] = max(days.get(job_id, ""), (named[0] if named else logged).isoformat())
    moment = datetime.now()
    for row in interviews.with_jobs(conn):
        if (day := row["at"][:10]) <= moment.date().isoformat() and interviews.round_state(row, moment) != interviews.CALLED_OFF:
            days[row["job_id"]] = max(days.get(row["job_id"], ""), day)
    return interviews.interviewed(conn, booked=True), days


def _made_together(job, key: str, other: str) -> bool:
    """Whether one press made both of a job's stamps, within the few seconds it takes."""
    try:
        return abs(datetime.fromisoformat(job[key]) - datetime.fromisoformat(job[other])) <= SAME_PRESS
    except (ValueError, TypeError):  # One it hasn't got, or edited by hand.
        return False


def day_came(job, key: str) -> date | None:
    """The day of one of a job's stamps, as it was where you were when that's known: the day kept with the application or
    the closing (store.DAY_OF), for what was stamped with either, such as a rejection's reply. Any other is the day it
    falls on here, or None for one that can't be read. The page's jobDay() is the same rule."""
    if _made_together(job, key, "applied_at"):
        return store.day_applied(job)
    day = score.parse_date(job[key])
    if job["closed_out_day"] and day and _made_together(job, key, "closed_out_at"):
        kept = store.day_of(job, "closed_out_at")
        # A board check closes a job without keeping the day, so one further off than time zones are is an earlier closing's.
        if abs(datetime.fromisoformat(job["closed_out_at"]).date() - kept) <= timedelta(days=1):
            return kept
    return day


def _last(jobs: list[dict[str, Any]], signs: list[dict[str, Any]], touched: dict[int, str]) -> str:
    """The last day anything passed between you: an application, a note, an answer, a round or a sign. Giving up on a
    job, as ghosted or withdrawn, isn't one. Empty when nothing has."""
    dates = [day_came(job, key) for job in jobs if job["applied_at"]
             for key in ("applied_at", "response_at", "interview_at", "offer_at", *(["closed_out_at"] if job["status"] in ANSWERED else []))]
    days = [day.isoformat() for day in dates if day] + [sign["day"] for sign in signs]
    return max([*days, *(touched[job["id"]] for job in jobs if job["id"] in touched)], default="")


def _one(key: str, jobs: list[dict[str, Any]], word: dict[str, Any] | None, touched: tuple[set[int], dict[int, str]]) -> dict[str, Any]:
    talked, days = touched
    name, *also = _names(jobs, (word or {}).get("name", ""))
    word = word or {"name": "", "you": None, "signs": []}
    sent = [job for job in jobs if job["applied_at"]]
    new = [job for job in jobs if job["status"] == "new" and not job["applied_at"] and not job["posting_closed_at"]]
    return {
        "key": key, "name": name, "also": also, "jobs": len(jobs), "sent": len(sent),
        "in_play": sum(job["status"] in WAITING for job in jobs), "new": len(new),
        "unseen": sum(not job.get("seen") for job in new),
        "interviews": sum(job["id"] in talked for job in sent),
        "signs": word["signs"], "they_want": bool(word["signs"]),
        "lately": any(_lately(date.fromisoformat(sign["day"]), datetime.now().astimezone().date()) for sign in word["signs"]),
        # `often` is what the count alone says, so the page knows whether unticking needs a no on record.
        "often": len(sent) >= ENOUGH_SENT, "you_said": word["you"],
        "you_want": word["you"] if word["you"] is not None else len(sent) >= ENOUGH_SENT,
        "last": _last(jobs, word["signs"], days),
    }


def listed_as(name: str | None) -> str:
    """What a job's company is listed under on Companies: its key, or a name of symbols alone, such as "...", as it's
    written, since that has no key (#742). Nothing can be logged about one of those."""
    return company_key(name) or " ".join((name or "").split())


def view(conn, jobs: Iterable[dict[str, Any]], sources: Iterable[dict[str, Any]], by_hand: Iterable[Any]) -> list[dict[str, Any]]:
    """Every company with a job here, or that either of you is interested in, those you've applied to most first. Each
    says whether a board of its is watched, since without one nothing new shows, or the page you check by hand.
    `jobs` are the page's own, with what you've looked at in `seen`."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for job in jobs:
        grouped.setdefault(listed_as(job["company"]), []).append(job)
    words, touched = said(conn), _touched(conn)
    watched = {company_key(row["company"]) for row in sources if row["company"] and not row["source_key"].startswith("inbox:")}
    pages = {company_key(entry["name"]): entry.get("url") for entry in by_hand if isinstance(entry, dict) and isinstance(entry.get("name"), str)}
    keys = [*grouped, *(key for key, word in words.items() if key not in grouped and (word["you"] or word["signs"]))]
    found = [{**_one(key, grouped.get(key, []), words.get(key), touched), "watched": key in watched, "by_hand": pages.get(key) or ""}
             for key in keys if key]
    return sorted(found, key=lambda c: (-c["sent"], not c["they_want"], not c["you_want"], -c["new"], c["name"].casefold()))


def of_job(conn, job) -> dict[str, Any] | None:
    """The company of one job, as view() has it, for the job's panel. None for a name with no letters or digits."""
    key = company_key(job["company"])
    if not key:
        return None
    columns = "id, company, status, applied_at, applied_day, response_at, interview_at, offer_at, closed_out_at, closed_out_day, posting_closed_at"
    jobs = [dict(row) for row in conn.execute(f"SELECT {columns} FROM jobs WHERE joined_to IS NULL") if company_key(row["company"]) == key]
    return _one(key, jobs, said(conn).get(key), _touched(conn))
