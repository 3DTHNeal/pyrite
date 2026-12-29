"""After the reply: interview rounds, the people on a job, a calendar file for either, and pausing the daily runs.

A round has a day, and a time if you know it, a kind (a phone screen, a technical round, an onsite and so on), who it's
with and, once it's over, notes on what was asked and how it went. The next round to come is the job's next step, so
the card and the to-do list show it as they show any next step, unless you wrote a next step of your own. Notes from
the rounds at an employer go to the next interview prep brief for that employer.

The people on a job are the recruiter, the hiring manager and anyone else you're dealing with, with their address if
you have it. Reply detection takes mail from any of those addresses as being about that employer's applications, which
catches outside recruiters and personal addresses that the employer's own domain never would.

Nothing here sends anything. A calendar file is a download for your own calendar, and pausing stops Pyrite's own
scheduled runs, nothing else.
"""
import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from . import util
from .store import ACTIVE, ONE_NAME_FROM, TODO_DUE, TODO_FIX, TODO_ROUND, TODO_URGENT, day_applied, get_job, get_meta, log_event, noon, now, set_meta

KINDS = {"phone_screen": "Phone screen", "recruiter": "Recruiter call", "hiring_manager": "Hiring manager", "technical": "Technical",
         "take_home": "Take-home", "panel": "Panel", "onsite": "Onsite", "final": "Final round", "other": "Interview"}
ROLES = {"recruiter": "Recruiter", "outside_recruiter": "Outside recruiter", "hiring_manager": "Hiring manager",
         "interviewer": "Interviewer", "referral": "Referral", "other": "Other"}
MAX_WITH = 300
MAX_NOTES = 5000
MAX_NAME = 120
EMAIL = re.compile(r"[^@\s<>\"',;]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
# How long a round with a time is taken to last, for its calendar event.
ROUND_MINUTES = 60
PAUSE_KEY = "paused_until"
FOREVER = "until-started"
RESUMED_KEY = "runs_resumed_at"
# A round this many days ahead or fewer is on the to-do list, to prepare for. One that's over asks how it went for this
# many days after, unless its notes are written.
UPCOMING_DAYS = 7
HOW_IT_WENT_DAYS = 2



# ---- Rounds ----

def _when(raw: Any) -> str:
    """A round's day, YYYY-MM-DD, or day and time, YYYY-MM-DDTHH:MM, as a date and time box sends them."""
    if raw in (None, ""):
        raise ValueError("Pick the round's day.")
    if isinstance(raw, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?", raw):
        try:
            (datetime.fromisoformat if "T" in raw else date.fromisoformat)(raw)
            return raw
        except ValueError:
            pass
    raise ValueError("Give the round's day as YYYY-MM-DD, with a time as YYYY-MM-DDTHH:MM if you know it.")


# How far from this year a round's can be, either way: a year mistyped in the day box, such as 0207 or 2072, isn't taken.
YEARS_OFF = 2


def check_year(conn, job_id: int, raw: Any, round_id: int = 0) -> None:
    """Refuse a day typed for a round, a new one or `round_id`, whose year is further off than YEARS_OFF, unless the
    application had been sent by then or the round has that day already."""
    at, job = _when(raw), _sent(conn, job_id)
    if round_id and at[:10] == str(_own_round(conn, job_id, round_id)["at"])[:10]:
        return
    year, now_year = int(at[:4]), date.today().year
    first = min(now_year - YEARS_OFF, day_applied(job).year)
    if not first <= year <= now_year + YEARS_OFF:
        raise ValueError(f"The round's year, {at[:4]}, isn't within {YEARS_OFF} years of this one. Check it.")


def _text(raw: Any, label: str, limit: int) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError(f"{label} should be text.")
    raw = raw.strip()
    if len(raw) > limit:
        raise ValueError(f"{label} is over {limit:,} characters.")
    return raw


def _round_fields(fields: dict[str, Any], partial: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "at" in fields or not partial:
        out["at"] = _when(fields.get("at"))
    if "kind" in fields or not partial:
        kind = fields.get("kind") or "other"
        if not isinstance(kind, str) or kind not in KINDS:
            raise ValueError("Pick the kind of round from the list.")
        out["kind"] = kind
    if "with_whom" in fields or not partial:
        out["with_whom"] = _text(fields.get("with_whom"), "Who it's with", MAX_WITH)
    if "notes" in fields or not partial:
        out["notes"] = _text(fields.get("notes"), "The notes", MAX_NOTES)
    return out


def _sent(conn, job_id: int):
    job = get_job(conn, job_id)
    if not job["applied_at"]:
        raise ValueError("Rounds and people go on an application you've sent. Mark it applied first.")
    return job


def add_round(conn, job_id: int, fields: dict[str, Any]) -> int:
    _sent(conn, job_id)
    values = _round_fields(fields, partial=False)
    cursor = conn.execute("INSERT INTO rounds (job_id, at, kind, with_whom, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                          (job_id, values["at"], values["kind"], values["with_whom"], values["notes"], now()))
    log_event(conn, job_id, "round_added", label(values, day=True))
    sync_next_step(conn, job_id)
    return int(cursor.lastrowid)


def _own_round(conn, job_id: int, round_id: int):
    row = conn.execute("SELECT * FROM rounds WHERE id = ? AND job_id = ?", (round_id, job_id)).fetchone()
    if row is None:
        raise ValueError("No such round on this job. It may have been taken off already.")
    return row


def spelled(name: str | None) -> str:
    """An employer's name as it's spelled, but for its case and spacing."""
    return " ".join((name or "").split()).casefold()


def one_name_from(conn) -> str:
    """The first day two spellings of an employer's name are one on the work search record (#769), or "" where every day is.
    An earlier day stays as it was counted, since you may have certified its week to the state."""
    return get_meta(conn, ONE_NAME_FROM) or ""


def employer_key(name: str | None, day: str = "", since: str = "") -> str:
    """An employer's name to match on, or with `day` and one_name_from() as `since`, to match on for the work search record
    of that day: "Contoso, Inc." and "Contoso" are one employer, as in My companies. It groups, finds and asks, and never
    joins two postings."""
    return util.employer_key(name) if day >= since else spelled(name)


def _day_rows(conn, round_id: int, day: str) -> list[Any]:
    rows = conn.execute("SELECT r.id, r.created_at, substr(r.at, 1, 10) AS day, j.company FROM rounds AS r "
                        "JOIN jobs AS j ON j.id = r.job_id WHERE substr(r.at, 1, 10) = ? OR r.id = ? ORDER BY r.id",
                        (day, round_id)).fetchall()
    since = one_name_from(conn)
    employer = next((employer_key(row["company"], day, since) for row in rows if row["id"] == round_id), None)
    return [row for row in rows if row["day"] == day and employer_key(row["company"], day, since) == employer]


def day_rounds(conn, round_id: int, day: str) -> list[int]:
    """The rounds on `day` at the employer of round `round_id`'s job, whichever of its jobs they're for: one interview
    on the work search record, as `worksearch` counts it. Empty if that round is gone."""
    return [row["id"] for row in _day_rows(conn, round_id, day)]


def off_with(rows: list[Any], off: dict[int, str]) -> set[int]:
    """Which of one interview's rounds are off the record, given those noted as taken off and when: each under the same
    spelling of the employer's name, and each added since. One there already under another spelling was an interview of
    its own when the note was made, and was left on, since taking a merged one off notes all its rounds."""
    noted = [(spelled(row["company"]), off[row["id"]]) for row in rows if row["id"] in off]
    return {row["id"] for row in rows for name, when in noted if spelled(row["company"]) == name or row["created_at"] >= when}


def release_rounds(conn, round_ids: list[int]) -> None:
    """Before rounds leave their day, deleted, moved to another day or gone with their job: a note that the day's
    interview was taken off the work search record, kept under one of them, moves to the rounds left on that day, so
    the day stays off rather than coming back under another round's name. Their own notes go, since a round's number
    is given again once the last is deleted, and a note left behind would take off the next round added."""
    going = set(round_ids)
    for round_id in round_ids:
        row = conn.execute("SELECT at FROM rounds WHERE id = ?", (round_id,)).fetchone()
        if row is None:
            continue
        day = str(row["at"])[:10]
        off = conn.execute("SELECT removed_at FROM work_search_off WHERE activity = ? AND day = ?",
                           (f"round-{round_id}", day)).fetchone()
        if off is not None:
            for other in off_with(_day_rows(conn, round_id, day), {round_id: off["removed_at"]}):
                if other not in going:
                    conn.execute("INSERT OR IGNORE INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)",
                                 (f"round-{other}", day, off["removed_at"]))
        conn.execute("DELETE FROM work_search_off WHERE activity = ?", (f"round-{round_id}",))


def update_round(conn, job_id: int, round_id: int, fields: dict[str, Any]) -> None:
    row = _own_round(conn, job_id, round_id)
    values = _round_fields(fields, partial=True)
    if not values:
        return
    if "at" in values and values["at"][:10] != str(row["at"])[:10]:
        release_rounds(conn, [round_id])
    conn.execute(f"UPDATE rounds SET {', '.join(f'{key} = ?' for key in values)} WHERE id = ?", (*values.values(), round_id))
    if values.get("at", row["at"]) != row["at"]:
        log_event(conn, job_id, "round_moved", f"{label(row, clock=False)}: {_at_words(row['at'])} → {_at_words(values['at'])}")
    sync_next_step(conn, job_id)


# The round last taken off a job, in `meta` by job, with what went with it, for Undo (#677).
REMOVED = "round_removed:"
# How long Undo still takes it back. The page offers it for ten seconds; this allows for a slow answer.
UNDO_MINUTES = 10
# The day of the follow-up reminder a round's step took the place of, in `meta` by job, or empty if there was none.
REMINDER = "round_reminder:"


def _around(conn, job_id: int, round_ids: list[int], day: str) -> dict[str, Any]:
    """What taking a round off changes besides the round: the job's next step, and the notes that the interviews of
    these rounds, on `day`, are off the work search record."""
    job = get_job(conn, job_id)
    marks = ", ".join("?" * len(round_ids))
    off = conn.execute(f"SELECT activity, day, removed_at FROM work_search_off WHERE activity IN ({marks}) ORDER BY activity",
                       [f"round-{number}" for number in round_ids]).fetchall()
    return {"step": [job["next_action"], job["next_action_date"], get_meta(conn, f"round_step:{job_id}")],
            "off": [list(row) for row in off if row["day"] == day]}


def delete_round(conn, job_id: int, round_id: int) -> None:
    """Take a round off, keeping it for `undo_round` until the next one goes or UNDO_MINUTES pass."""
    row = _own_round(conn, job_id, round_id)
    day = str(row["at"])[:10]
    beside = day_rounds(conn, round_id, day)
    before = _around(conn, job_id, beside, day)
    # Its interview leaves the work search record with it, unless another round that day keeps it there.
    release_rounds(conn, [round_id])
    conn.execute("DELETE FROM rounds WHERE id = ?", (round_id,))
    log_event(conn, job_id, "round_removed", label(row, day=True))
    event = conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
    sync_next_step(conn, job_id, gone=[label(row)])
    # Only the latest is kept, over every job, so what you took off for good doesn't stay in the database.
    conn.execute("DELETE FROM meta WHERE key LIKE ?", (REMOVED + "%",))
    set_meta(conn, f"{REMOVED}{job_id}", json.dumps({"round": dict(row), "before": before, "at": now(), "event": event,
                                                     "after": _around(conn, job_id, beside, day)}))


def undo_round(conn, job_id: int, round_id: int, moment: datetime | None = None) -> None:
    """Put back the round just taken off, with its notes, its place on the work search record and the next step it set,
    and take its line off the timeline. What you've changed since, such as a next step you wrote, stays."""
    key = f"{REMOVED}{job_id}"
    try:
        kept = json.loads(get_meta(conn, key) or "null")
    except ValueError:
        kept = None
    if not kept or kept["round"]["id"] != round_id:
        raise ValueError("Nothing to undo: only the round just taken off can be put back.")
    if (moment or datetime.now(UTC)) - datetime.fromisoformat(kept["at"]) > timedelta(minutes=UNDO_MINUTES):
        conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        conn.commit()
        raise ValueError("That was too long ago to undo. Add the round again.")
    _sent(conn, job_id)
    row, before, after = kept["round"], kept["before"], kept["after"]
    # A round added since may have been given its number.
    number = None if conn.execute("SELECT 1 FROM rounds WHERE id = ?", (round_id,)).fetchone() else round_id
    number = conn.execute("INSERT INTO rounds (id, job_id, at, kind, with_whom, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (number, *(row[name] for name in ("job_id", "at", "kind", "with_whom", "notes", "created_at")))).lastrowid
    names = {f"round-{round_id}": f"round-{number}"}
    # One left that day which the removal left off, and which has no note now, had its interview put back on the record since,
    # so there it stays, this round with it.
    that_day = str(row["at"])[:10]
    noted = {activity for (activity,) in conn.execute("SELECT activity FROM work_search_off WHERE day = ?", (that_day,))}
    beside = {f"round-{each}" for each in day_rounds(conn, number, that_day)}
    put_back = any(activity in beside and activity not in noted for activity, _day, _at in after["off"])
    for activity, day, _at in after["off"]:
        if [activity, day] not in [entry[:2] for entry in before["off"]]:
            conn.execute("DELETE FROM work_search_off WHERE activity = ? AND day = ?", (activity, day))
    if not put_back:
        conn.executemany("INSERT OR IGNORE INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)",
                         [(names.get(activity, activity), day, at) for activity, day, at in before["off"]])
    conn.execute("DELETE FROM events WHERE id = ? AND kind = 'round_removed'", (kept["event"],))
    conn.execute("DELETE FROM meta WHERE key = ?", (key,))
    if _around(conn, job_id, [number], row["at"][:10])["step"] == after["step"]:
        action, on, step = before["step"]
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (action, on, job_id))
        if step is not None:
            set_meta(conn, f"round_step:{job_id}", step)
    else:
        sync_next_step(conn, job_id)


def rounds(conn, job_id: int) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT * FROM rounds WHERE job_id = ? ORDER BY at, id", (job_id,))]


def _clock(at: str) -> str:
    moment = datetime.fromisoformat(at)
    return moment.strftime("%I:%M %p").lstrip("0")


def _day_words(at: str) -> str:
    """A round's day, with its year when that isn't this one: "Thu Dec 10", "Tue Jan 6, 2026"."""
    on = date.fromisoformat(at[:10])
    return f"{on:%a %b} {on.day}" + ("" if on.year == date.today().year else f", {on.year}")


def _at_words(at: str) -> str:
    """A round's day, and its time if it has one: "Thu Dec 10, 9:00 AM"."""
    return _day_words(at) + (f", {_clock(at)}" if "T" in at else "")


def label(row, clock: bool = True, day: bool = False) -> str:
    """The line a round puts in the next step: its kind, who it's with and its time, as "Onsite with the team, 9:00 AM".
    With `day`, for its timeline line, the day too, as "Onsite with the team, Thu Dec 10, 9:00 AM"."""
    text = KINDS.get(row["kind"], "Interview")
    if row["with_whom"]:
        text += f" with {row['with_whom']}"
    if day and row["at"]:
        text += f", {_day_words(row['at'])}"
    if clock and "T" in row["at"]:
        text += f", {_clock(row['at'])}"
    return text


def sync_next_step(conn, job_id: int, gone: list[str] | None = None) -> None:
    """Make the next round to come the job's next step, unless you wrote one of your own. A step a round set, or the
    follow-up reminder, gives way to it; once no round is to come, a step a round set is cleared. With the last to come
    `gone`, taken off, a job still waiting to hear has the reminder it gave way to again (#908). With no round to come,
    today's last stays the step until the day is out, for what came of it."""
    job = get_job(conn, job_id)
    if job["status"] not in ACTIVE:
        return  # A closed job has no next step.
    moment = datetime.now()
    all_rounds = rounds(conn, job_id)
    # The step a round last set is remembered, since editing that round changes the words it would set now.
    key, reminder = f"round_step:{job_id}", f"{REMINDER}{job_id}"
    ours = {label(row) for row in all_rounds} | set(gone or []) | {get_meta(conn, key) or ""}
    ours.discard("")
    current = job["next_action"] or ""
    if current and current != "Follow up" and current not in ours:
        return
    ahead = [row for row in all_rounds if not _over(row["at"], moment)]
    upcoming = ahead[:1] or [row for row in all_rounds if row["at"][:10] == moment.date().isoformat()][-1:]
    if upcoming:
        first = upcoming[0]
        if current not in ours:
            set_meta(conn, reminder, (job["next_action_date"] or "") if current else "")
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (label(first), first["at"][:10], job_id))
        set_meta(conn, key, label(first))
    elif current in ours:
        due = get_meta(conn, reminder) if gone and job["status"] == "applied" else ""
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", ("Follow up" if due else "", due or None, job_id))


def move_on(conn, moment: datetime | None = None) -> None:
    """Where the round a next step stands for is over and another is to come, make that one the step (#944). Nothing else
    does as the hour goes by, so the pages would stay on the first of two rounds in one day. A step whose day or words you
    changed isn't the round's any more, and stays."""
    moment = moment or datetime.now()
    by_job: dict[int, list[Any]] = {}
    for row in conn.execute(f"""SELECT r.job_id, r.at, r.kind, r.with_whom, j.next_action, j.next_action_date FROM rounds AS r
                                JOIN jobs AS j ON j.id = r.job_id WHERE j.next_action != '' AND j.status IN ({", ".join("?" * len(ACTIVE))})
                                ORDER BY r.at, r.id""", ACTIVE):
        by_job.setdefault(row["job_id"], []).append(row)
    for job_id, rows in by_job.items():
        step, day = rows[0]["next_action"], rows[0]["next_action_date"]
        ahead = next((row for row in rows if not _over(row["at"], moment)), None)
        if ahead and any(_over(row["at"], moment) and (label(row), row["at"][:10]) == (step, day) for row in rows):
            conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (label(ahead), ahead["at"][:10], job_id))
            set_meta(conn, f"round_step:{job_id}", label(ahead))


def earlier_rounds_text(conn, job) -> str:
    """Notes from rounds at the same employer, earliest first, for an interview prep brief. Empty when there are none."""
    employer = employer_key(job["company"])
    rows = [row for row in conn.execute("SELECT r.*, j.title, j.company FROM rounds r JOIN jobs j ON j.id = r.job_id "
                                        "WHERE r.notes != '' ORDER BY r.at, r.id") if employer_key(row["company"]) == employer]
    if not rows:
        return ""
    lines = [f"- {row['at'][:10]}, {label(row)} ({row['title']}): {' '.join(row['notes'].split())}" for row in rows]
    return "\n".join(lines)


def _over(at: str, now: datetime) -> bool:
    """Whether a round has happened, as the work search record counts it (#528): a day gone by, or a time today that has
    come. A round today with no time is still ahead, since it may be any time today."""
    day = date.fromisoformat(at[:10])
    if day != now.date():
        return day < now.date()
    return "T" in at and datetime.fromisoformat(at) <= now


def _moment(iso: str) -> datetime:
    value = datetime.fromisoformat(iso)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def closing_known(job) -> bool:
    """Whether the day a job closed is on record. An application added after it had ended has only the day it was sent, so
    its outcome is stamped with that (tracking.record_outcome), and a stamp that's the applied one says nothing (#766)."""
    return bool(job["closed_out_at"]) and job["closed_out_at"] != job["applied_at"]


def reply_known(job) -> bool:
    """Whether the day an employer first answered is on record: as closing_known, for the reply (#897)."""
    return bool(job["response_at"]) and job["response_at"] != job["applied_at"]


# What says whether a round happened: the round's own columns, and its job's, as round_state reads them.
_WITH_JOBS = """SELECT r.*, j.company, j.title, j.status, j.status_changed_at, j.applied_at, j.offer_at, j.closed_out_at, j.closed_out_day
                FROM rounds AS r JOIN jobs AS j ON j.id = r.job_id ORDER BY r.at, r.id"""
HELD, AHEAD, CALLED_OFF = "held", "ahead", "called off"
# The endings that call off what was booked. Ghosted is a guess, so it calls nothing off.
ENDS = ("rejected", "withdrawn", "accepted")


def with_jobs(conn) -> list[dict[str, Any]]:
    """Every round by its day, with what round_state reads of its job."""
    logs: dict[int, list[tuple[str, str]]] = {}
    for job_id, kind, ts in conn.execute("SELECT job_id, kind, ts FROM events WHERE job_id IN (SELECT job_id FROM rounds) ORDER BY id"):
        logs.setdefault(job_id, []).append((kind, ts))
    return [{**dict(row), "log": logs.get(row["job_id"], [])} for row in conn.execute(_WITH_JOBS)]


def of_job(conn, job_id: int) -> list[tuple[str, str]]:
    """One job's timeline, as with_jobs has it."""
    return [(kind, ts) for kind, ts in conn.execute("SELECT kind, ts FROM events WHERE job_id = ? ORDER BY id", (job_id,))]


def _endings(job) -> list[tuple[str, str | None]]:
    """Each time a job ended, and when it was opened again, or None while it's still closed or nothing says when. An ending
    is read from the timeline, where reopening the job leaves it, but for one whose day isn't known (closing_known)."""
    found: list[tuple[str, str | None]] = []
    closed: list[str] = []  # The endings since the job was last open.
    again = False  # Whether it was opened again, which a line dated before the ending, as a reply added late is, doesn't say when.
    for kind, ts in job["log"]:
        again = bool(closed) and (again or kind in ACTIVE)
        if again and _moment(ts) > max(map(_moment, closed)):
            found += [(stamp, ts) for stamp in closed]
            closed, again = [], False
        if kind in ENDS and ts != job["applied_at"]:
            closed.append(ts)
            again = False
    back = job["status_changed_at"] if job["status"] in ACTIVE else None
    found += [(stamp, back if back and _moment(back) > _moment(stamp) else None) for stamp in closed]
    if job["status"] in ENDS and closing_known(job) and job["closed_out_at"] not in closed:
        found.append((job["closed_out_at"], None))
    return found


def _later(at: str, stamp: str, job) -> bool | None:
    """Whether a round is later than a stamp of its job's, or None on the same day where only the day of either is known."""
    kept = job["closed_out_day"] if stamp == job["closed_out_at"] else None
    here = _moment(stamp).astimezone().replace(tzinfo=None)
    day, on = date.fromisoformat(kept) if kept else here.date(), date.fromisoformat(at[:10])
    if on != day:
        return on > day
    # store.set_status stamps a day you gave with its noon, or the second after you applied.
    only_day = stamp == noon(day) or (job["applied_at"] and _moment(stamp) - _moment(job["applied_at"]) == timedelta(seconds=1))
    return None if "T" not in at or only_day or here.date() != day else datetime.fromisoformat(at) > here


def round_state(row, moment: datetime) -> str:
    """Whether a round, one of with_jobs(), was held by `moment`, the one rule for every count (#766). One that's past was,
    unless its job had ended by the round's own time, with the round on it by then: that one was called off, and stays so
    once the job is open again. One added since tells of an interview that happened."""
    over = _over(row["at"], moment)
    if not over and row["status"] in ACTIVE:
        return AHEAD
    for ended, back in _endings(row):
        if (_later(row["at"], ended, row) and _moment(row["created_at"]) <= _moment(ended)
                and (back is None or _later(row["at"], back, row) is False)):
            return CALLED_OFF
    return HELD if over else AHEAD


def interview_days(conn, moment: datetime | None = None, booked: bool = False) -> dict[int, str]:
    """The day of each job's first interview, by its rounds: those held and, with `booked`, those still ahead on a job
    still going. A take-home isn't an interview."""
    moment = moment or datetime.now()
    found: dict[int, str] = {}
    for row in with_jobs(conn):
        if row["kind"] != "take_home" and ((state := round_state(row, moment)) == HELD
                                           or booked and state == AHEAD and row["status"] in ACTIVE):
            found.setdefault(row["job_id"], row["at"][:10])
    return found


def none_held(conn, moment: datetime | None = None) -> set[int]:
    """The jobs whose every interview round was called off, so pressing Interview for one says nothing of having had it."""
    moment = moment or datetime.now()
    states: dict[int, set[str]] = {}
    for row in with_jobs(conn):
        if row["kind"] != "take_home":
            states.setdefault(row["job_id"], set()).add(round_state(row, moment))
    return {job_id for job_id, found in states.items() if found == {CALLED_OFF}}


def interviewed(conn, moment: datetime | None = None, booked: bool = False) -> set[int]:
    """The jobs that got you an interview: the ones you moved to Interviewing or an offer, and those with a round held,
    or `booked` (#768). Every count and judgement of how far an application got goes by this."""
    moved = conn.execute("SELECT id FROM jobs WHERE interview_at IS NOT NULL OR offer_at IS NOT NULL "
                         "OR status IN ('interviewing', 'offer', 'accepted')")
    return {row[0] for row in moved} | set(interview_days(conn, moment, booked))


def _unwritten(row, now: datetime) -> bool:
    """Whether To do asks how a round went: it's over, HOW_IT_WENT_DAYS ago or less, and has no notes."""
    day = date.fromisoformat(row["at"][:10])
    return _over(row["at"], now) and not row["notes"] and (now.date() - day).days <= HOW_IT_WENT_DAYS


def standing(conn, now: datetime | None = None) -> dict[int, tuple[str, date]]:
    """Where each job with rounds stands with them, and the day of its last: "ahead" with one still to come, "asked" while
    To do asks how one went, "noted" once the last has its notes, or "over" with nothing written of it."""
    now = now or datetime.now()
    by_job: dict[int, list[Any]] = {}
    for row in conn.execute("SELECT job_id, at, notes FROM rounds ORDER BY at, id"):
        by_job.setdefault(row["job_id"], []).append(row)
    found = {}
    for job_id, rows in by_job.items():
        last = rows[-1]
        stands = ("ahead" if not all(_over(row["at"], now) for row in rows) else "asked" if any(_unwritten(row, now) for row in rows)
                  else "noted" if last["notes"] else "over")
        found[job_id] = (stands, date.fromisoformat(last["at"][:10]))
    return found


def day_words(day: date, today: date) -> str:
    """ "Today", "Tomorrow", "Yesterday", or the day as "Thu Dec 23". """
    named = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get((day - today).days)
    return named or f"{day:%a %b} {day.day}"


def round_orders(conn, now: datetime | None = None, prep_line: Callable[[Any], str] | None = None) -> list[dict[str, Any]]:
    """To-do items for the rounds on jobs still going (#535). A round in the next UPCOMING_DAYS days is Upcoming, to
    prepare for; one still ahead today is Act now; one that's over asks How it went, for HOW_IT_WENT_DAYS days, until
    its notes are written, since the next prep brief for that employer reads them. Each opens the job on its Documents
    tab, where the prep brief is, and `prep_line(job)` says what's there for it. They sit right under Send, and a round
    tomorrow above it (#558)."""
    now = now or datetime.now()
    today = now.date()
    first, last = today - timedelta(days=HOW_IT_WENT_DAYS), today + timedelta(days=UPCOMING_DAYS)
    statuses = ", ".join("?" * len(ACTIVE))
    rows = conn.execute(
        f"""SELECT r.*, j.company, j.title, j.status, j.app_folder FROM rounds AS r JOIN jobs AS j ON j.id = r.job_id
            WHERE j.status IN ({statuses}) AND substr(r.at, 1, 10) BETWEEN ? AND ? ORDER BY r.at, r.id""",
        (*ACTIVE, first.isoformat(), last.isoformat())).fetchall()
    found = []
    for row in rows:
        day = date.fromisoformat(row["at"][:10])
        when = day_words(day, today) + (f", {_clock(row['at'])}" if "T" in row["at"] else "")
        if _over(row["at"], now):
            if not _unwritten(row, now):
                continue
            found.append({"rank": TODO_ROUND, "kind": "How it went", "job_id": row["job_id"], "round_id": row["id"], "drawer": "overview",
                          "text": f"{row['company']}: {label(row)}",
                          "own": f"{when}.", "detail": f"{when}. Write down what was asked and how it went."})
            continue
        line = prep_line(row) if prep_line else ""
        # Today's is Act now. Tomorrow's leads the list too, since the evening before is when it's prepared (#558).
        found.append({"rank": TODO_URGENT if (day - today).days <= 1 else TODO_ROUND, "kind": "Act now" if day == today else "Upcoming",
                      "job_id": row["job_id"], "round_id": row["id"], "drawer": "documents",
                      "text": f"{row['company']}: {label(row, clock=False)}", "detail": f"{when}. {line}".strip()})
    return found


def _no_day(job: dict[str, Any], talked: bool) -> str:
    """What to write down for a job with nothing dated. A step of its own words with no day is named, and `talked` says
    a round is behind it."""
    if job["next_action"] and not job["round_step"]:
        return f"{job['next_action'].rstrip('.')} has no day yet."
    if job["status"] == "interviewing":
        return "Add the next interview's day." if talked else "Add the interview's day."
    return ("Write down the day they need your answer by." if job["status"] == "offer"
            else "They wrote back. Write down what you owe them and by when.")


# The stages after a reply, in the order To do lists what each has coming up: an offer's answer first.
AFTER_REPLY = ("offer", "interviewing", "responded")


def step_orders(conn, jobs: list[dict[str, Any]], said: set[int], taken: bool, today: date) -> list[dict[str, Any]]:
    """To-do items for the jobs that heard back, by their next step (#754): one within UPCOMING_DAYS is Upcoming, and a
    job with nothing dated to come is asked for its day. One that's due is Act now's or Follow up's. `said` are the jobs
    a round's own item covers, so none is listed twice. A job with a possible reply waits until that's read, and once
    you've `taken` an offer, Wrap up asks for the rest."""
    last: dict[int, str] = {}
    for job_id, at in conn.execute("SELECT job_id, MAX(substr(at, 1, 10)) FROM rounds GROUP BY job_id"):
        last[job_id] = at
    found = []
    for job in sorted((j for j in jobs if j["status"] in AFTER_REPLY), key=lambda j: AFTER_REPLY.index(j["status"])):
        if job["id"] in said or job["possible_reply"]:
            continue
        item = {"rank": TODO_ROUND, "job_id": job["id"], "text": f"{job['company']}: {job['title']}", "drawer": "overview", "focus": "step"}
        try:
            day = date.fromisoformat(job["next_action_date"] or "")
        except ValueError:
            day = None
        if day and day <= today and job["round_step"]:
            day = None  # The step of a round that's over, which nothing clears.
        if day:
            ahead = (day - today).days
            if 0 < ahead <= UPCOMING_DAYS and not job["round_step"]:
                # Tomorrow's leads, as a round's does. A reply's is ranked as its Follow up will be on the day.
                rank = TODO_DUE if job["status"] == "responded" else TODO_URGENT if ahead == 1 else TODO_ROUND
                step = job["next_action"] or "Next step"
                found.append({**item, "rank": rank, "kind": "Upcoming",
                              "detail": f"{day_words(day, today)}. {step}{'' if step[-1:] in '.?!…' else '.'}"})
        elif not taken and last.get(job["id"], "") < today.isoformat():
            # An offer's answer day is one of its terms, which set the next step.
            opens = "round" if job["status"] == "interviewing" else "terms" if job["status"] == "offer" and not job["next_action"] else "step"
            found.append({**item, "kind": "Set a day", "detail": _no_day(job, job["id"] in last), "focus": opens})
    return found


def round_steps(conn) -> set[int]:
    """The jobs whose next step is one a round set, which round_orders covers, so the next step's own Act now or Follow
    up would only say it again, or call a round that's over due."""
    steps: dict[int, set[str]] = {}
    for row in conn.execute("SELECT * FROM rounds"):
        steps.setdefault(row["job_id"], set()).add(label(row))
    return {row["id"] for row in conn.execute("SELECT id, next_action FROM jobs WHERE next_action != ''")
            if row["next_action"] in steps.get(row["id"], set())}


def step_over(conn, job_id: int, moment: datetime | None = None) -> bool:
    """Whether a job's next step is a round's, on its day, that's over with none to come: no step at all (#754)."""
    moment = moment or datetime.now()
    job, all_rounds = get_job(conn, job_id), rounds(conn, job_id)
    return (all(_over(row["at"], moment) for row in all_rounds)
            and any((label(row), row["at"][:10]) == (job["next_action"], job["next_action_date"]) for row in all_rounds))


# ---- People ----

def add_person(conn, job_id: int, fields: dict[str, Any]) -> int:
    job = _sent(conn, job_id)
    name = _text(fields.get("name"), "The name", MAX_NAME)
    if not name:
        raise ValueError("Give the person's name.")
    role = fields.get("role") or "other"
    if not isinstance(role, str) or role not in ROLES:
        raise ValueError("Pick their role from the list.")
    email = _text(fields.get("email"), "The address", 254).lower()
    if email and not EMAIL.fullmatch(email):
        raise ValueError(f"{email} isn't an email address.")
    if email:
        from . import inbox

        domain = email.rpartition("@")[2]
        # A shared sender, such as an applicant tracker's no-reply, would make every message from it look like a reply.
        # Not where the employer is the one that makes it.
        if inbox._within(domain, inbox.JOB_BOARDS) or inbox._within(domain, inbox.ATS_DOMAINS) and not inbox.own_part(job["company"], domain):
            raise ValueError(f"{email} is a job board's or an applicant tracker's address, which sends for many employers. "
                             "Give the person's own address, or leave it empty.")
    cursor = conn.execute("INSERT INTO people (job_id, name, role, email, created_at) VALUES (?, ?, ?, ?, ?)",
                          (job_id, name, role, email, now()))
    log_event(conn, job_id, "person_added", f"{name}, {ROLES[role].lower()}")
    return int(cursor.lastrowid)


def delete_person(conn, job_id: int, person_id: int) -> None:
    row = conn.execute("SELECT * FROM people WHERE id = ? AND job_id = ?", (person_id, job_id)).fetchone()
    if row is None:
        raise ValueError("No such person on this job.")
    conn.execute("DELETE FROM people WHERE id = ?", (person_id,))
    log_event(conn, job_id, "person_removed", f"{row['name']}, {ROLES.get(row['role'], 'other').lower()}")


def people(conn, job_id: int) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT * FROM people WHERE job_id = ? ORDER BY id", (job_id,))]


def addresses(conn) -> dict[str, set[str]]:
    """The addresses of the people on your applications, by employer (util.employer_key), for reply detection."""
    found: dict[str, set[str]] = {}
    for row in conn.execute("SELECT j.company, p.email FROM people p JOIN jobs j ON j.id = p.job_id WHERE p.email != ''"):
        found.setdefault(util.employer_key(row["company"]), set()).add(row["email"].lower())
    return found


# ---- A calendar file ----

def _escape(text: str) -> str:
    # Any line break becomes one escaped \n, and other control characters go, so no text can start a line of its own.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text.replace("\r\n", "\n").replace("\r", "\n"))
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """Lines of at most 75 bytes, each after the first starting with a space, as calendar files need."""
    out: list[str] = []
    rest = line
    # A line after the first has room for 74, since its leading space is the 75th.
    while len(rest.encode()) > (limit := 75 if not out else 74):
        cut = limit
        while len(rest[:cut].encode()) > limit:
            cut -= 1
        out.append(rest[:cut])
        rest = rest[cut:]
    out.append(rest)
    return [out[0], *(" " + part for part in out[1:])]


def calendar(conn, job_id: int, round_id: int | None) -> str:
    """A calendar file for a round, at its own local time, or for the job's next step, as an all-day event."""
    job = get_job(conn, job_id)
    where = f"{job['company']}: {job['title']}"
    if round_id is not None:
        row = _own_round(conn, job_id, round_id)
        what, at = f"{label(row, clock=False)}: {job['company']}", row["at"]
        notes = f"{where}. Job {job_id} in Pyrite."
    else:
        if not job["next_action_date"]:
            raise ValueError("This job's next step has no date, so there's nothing to put in a calendar.")
        what, at, notes = f"{job['next_action'] or 'Next step'}: {job['company']}", job["next_action_date"], f"{where}. Job {job_id} in Pyrite."
    if "T" in at:
        start = datetime.fromisoformat(at)
        end = start + timedelta(minutes=ROUND_MINUTES)
        times = [f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}"]
    else:
        day = date.fromisoformat(at)
        times = [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Pyrite//Job search//EN", "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
             f"UID:pyrite-job-{job_id}-{'round-' + str(round_id) if round_id is not None else 'next-step'}@localhost",
             f"DTSTAMP:{datetime.now(UTC):%Y%m%dT%H%M%SZ}",
             *times, f"SUMMARY:{_escape(what)}", f"DESCRIPTION:{_escape(notes)}", "END:VEVENT", "END:VCALENDAR"]
    return "".join(part + "\r\n" for line in lines for part in _fold(line))


# ---- Pausing the daily runs ----

def pause(conn, until: str) -> None:
    """Hold the scheduled pan and daily run until the day `until`, when they start again, or until you start them
    again if it's empty."""
    if until:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", until):
                raise ValueError
            day = date.fromisoformat(until)
        except ValueError:
            raise ValueError("Give the day to start again as YYYY-MM-DD.") from None
        if day <= datetime.now().astimezone().date():
            raise ValueError("Pick a day after today to start again, or leave it empty to pause until you start them again.")
    set_meta(conn, PAUSE_KEY, until or FOREVER)


def resume(conn) -> None:
    conn.execute("DELETE FROM meta WHERE key = ?", (PAUSE_KEY,))
    # When, so the health checks don't call a run overdue that the pause held back (health.py).
    set_meta(conn, RESUMED_KEY, now())


def paused(conn) -> dict[str, Any] | None:
    """{"until": the day they start again, or None for until you say}, or None when they aren't paused."""
    value = get_meta(conn, PAUSE_KEY)
    if not value:
        return None
    if value == FOREVER:
        return {"until": None}
    if value <= datetime.now().astimezone().date().isoformat():
        return None
    return {"until": value}


def orders(conn) -> list[dict[str, Any]]:
    """A to-do item on the day a pause runs out, so someone who paused for a holiday knows the runs are back on."""
    value = get_meta(conn, PAUSE_KEY)
    if value != datetime.now().astimezone().date().isoformat():
        return []
    return [{"rank": TODO_FIX, "kind": "Runs back on", "job_id": None, "tab": "settings/run",
             "text": "The daily runs start again today, after your pause.",
             "detail": "They run on their schedule from now on. Settings, Daily run pauses them again."}]
