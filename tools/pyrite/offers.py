"""An offer's terms as you write them down, taking an offer, and wrapping up the search once you have.

A job's pay range comes from its posting. An offer's terms come later, from the employer, in a call or a letter, so you
write them on the Offer page: the base pay, by the year or by the hour, any bonus and equity in your own words, the day
you'd start and the day they need your answer by. They're kept with the job, as JSON in `offer_terms`, and the page
lines them up when there are two offers or more.

Taking an offer is a status of its own, `accepted`: the best way a job can close. It changes no other job. Withdrawing
from an application is something you tell that employer, and Pyrite contacts no one, so the jobs still in play stay as
they are until you say so. While the offer you took stands, the Offer page and the to-do list say what's left, and
`wrap_up` records withdrawing from every application still in play, or passing on every draft not yet sent, at once.
An offer stands until you apply somewhere after taking it, which starts a new search.
"""
import json
import math
import re
from datetime import date
from typing import Any

from . import interviews, pay
from .store import TODO_DUE, TODO_ROUND, TODO_URGENT, get_job, log_event, set_status

ACCEPTED = "accepted"
# The next step an offer's answer-by date sets, as "Follow up" is the one applying sets. One you write yourself stays.
ANSWER_STEP = "Answer the offer"
# The longest each text field takes, as the page's boxes stop typing at them.
LIMITS = {"bonus": 120, "equity": 160}
PERS = ("year", "hour")
FIELDS = ("base", "per", "currency", "bonus", "equity", "start", "answer_by")
# A base pay above this was mistyped. A year's below FLOOR is an hourly rate given as a year's.
MOST = 100_000_000
FLOOR = 1000
# Applications that could still end in an offer, and the drafts that haven't gone out, as wrapping up closes them.
IN_PLAY = ("applied", "responded", "interviewing", "offer")
UNSENT = ("shortlisted", "needs_fix", "ready")
WRAP_UP = {"applications": (IN_PLAY, "withdrawn"), "drafts": (UNSENT, "passed")}


def read(row) -> dict[str, Any] | None:
    """A job's terms from its row, or None when none were written down. Anything unreadable counts as none."""
    raw = row["offer_terms"]
    try:
        terms = json.loads(raw) if raw else None
    except ValueError:
        return None
    return terms if isinstance(terms, dict) and terms else None


def _day(raw: Any, label: str) -> str:
    if raw in (None, ""):
        return ""
    # The pattern first, since fromisoformat also takes forms such as 20260102 that the page never sends.
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise ValueError(f"{label} isn't a date. Give it as YYYY-MM-DD.")
    try:
        date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"{label}, {raw}, isn't a day on the calendar.") from None
    return raw


def _amount(raw: Any) -> float | None:
    """The base pay as a number, from a number or from text such as "158,000" or "$158k"."""
    if raw in (None, ""):
        return None
    if isinstance(raw, bool):
        raise ValueError("The base pay should be a number.")
    if isinstance(raw, str):
        # A comma parts thousands, or lakhs, so "98,50" is a slip or a decimal comma and is never read as 9850.
        found = re.fullmatch(r"\$?\s*((?:\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d+)?)\s*([kK])?", raw.strip())
        if not found:
            raise ValueError(f"The base pay, {raw.strip()!r}, isn't a number. Give it in figures, such as 158000 or 76.50.")
        value = float(found[1].replace(",", "")) * (1000 if found[2] else 1)
    elif isinstance(raw, int | float):
        value = float(raw)
    else:
        raise ValueError("The base pay should be a number.")
    if not math.isfinite(value) or value <= 0 or value > MOST:
        raise ValueError("The base pay should be a positive figure, such as 158000 a year or 76 an hour.")
    return round(value, 2)


def clean(raw: Any, currency: str) -> dict[str, Any] | None:
    """The terms a request gives, checked, without the empty ones. None when every field is empty. `currency` is the
    one a base pay is in when the request names none. Anything that can't be stored as it is raises ValueError."""
    if not isinstance(raw, dict):
        raise ValueError("The offer's terms should come as a set of fields.")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise ValueError(f"An offer has no field called {unknown[0]!r}.")
    terms: dict[str, Any] = {}
    base = _amount(raw.get("base"))
    if base is not None:
        per = raw.get("per") or "year"
        if per not in PERS:
            raise ValueError("The base pay is by the year or by the hour.")
        if per == "year" and base < FLOOR:
            raise ValueError(f"A year's base pay of {base:g} looks like an hourly rate. Choose an hour, or give the year's figure.")
        code = raw.get("currency") or currency
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z]{3}", code):
            raise ValueError("The currency should be a three-letter code, such as USD.")
        terms.update(base=base, per=per, currency=code.upper())
    for key, label in (("bonus", "The bonus"), ("equity", "The equity")):
        value = raw.get(key)
        if value in (None, ""):
            continue
        if not isinstance(value, str):
            raise ValueError(f"{label} should be text.")
        value = " ".join(value.split())
        if len(value) > LIMITS[key]:
            raise ValueError(f"{label} can be at most {LIMITS[key]} characters, and that's {len(value)}. Shorten it and try again.")
        if value:
            terms[key] = value
    for key, label in (("start", "The start date"), ("answer_by", "The answer-by date")):
        day = _day(raw.get(key), label)
        if day:
            terms[key] = day
    return terms or None


def yearly(terms: dict[str, Any] | None) -> float | None:
    """The base pay for a year, counting an hourly rate as pay.py counts one in a posting. None without a base."""
    if not terms or not terms.get("base"):
        return None
    return float(terms["base"]) * pay.PER_YEAR[terms.get("per", "year")]


def _figure(amount: float, currency: str) -> str:
    shown = f"{amount:,.2f}".removesuffix(".00")
    return f"${shown}" if currency == "USD" else f"{currency} {shown}"


def _date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day:%b} {day.day}, {day.year}"


def summary(terms: dict[str, Any] | None) -> str:
    """The terms in a line, for the job's timeline."""
    if not terms:
        return "Cleared the offer's terms."
    parts = []
    if terms.get("base"):
        parts.append(f"Base {_figure(terms['base'], terms.get('currency', 'USD'))} {'an hour' if terms.get('per') == 'hour' else 'a year'}")
    parts += [f"{label} {terms[key]}" for key, label in (("bonus", "bonus"), ("equity", "equity")) if terms.get(key)]
    parts += [f"{label} {_date(terms[key])}" for key, label in (("start", "starting"), ("answer_by", "answer by")) if terms.get(key)]
    text = "; ".join(parts)
    return text[:1].upper() + text[1:] + "."


def follow_answer(conn, job_id: int, before: str | None = None) -> None:
    """Keep an offer's next step on the day they need your answer by, which is when the to-do list raises it.

    With an answer-by date, the next step becomes "Answer the offer" on that day, unless the next step is one you set
    yourself, or a round's still to come. Without one, a step the date set before, `before`, goes with it. Only an offer
    has its step kept so."""
    job = get_job(conn, job_id)
    if job["status"] != "offer":
        return
    answer = (read(job) or {}).get("answer_by")
    step, step_date = job["next_action"] or "", job["next_action_date"]
    if answer and (step == ANSWER_STEP or (not step and not step_date) or interviews.step_over(conn, job_id)):
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (ANSWER_STEP, answer, job_id))
    elif not answer and step == ANSWER_STEP and step_date and step_date == before:
        conn.execute("UPDATE jobs SET next_action = '', next_action_date = NULL WHERE id = ?", (job_id,))


def step_again(conn, job_id: int) -> None:
    """For a job whose own next step was cleared, by you or as it closed: the next round to come, or else the day an offer
    needs your answer by, is its next step again."""
    if interviews.standing(conn).get(job_id, ("",))[0] == "ahead":
        interviews.sync_next_step(conn, job_id)
    follow_answer(conn, job_id)


def move_steps_on(conn) -> None:
    """Move each next step whose round is over on to what comes next, as the hours go by: the next round, or the day an
    offer needs your answer by, which also fills a step left empty. Writes nothing where there's neither."""
    interviews.move_on(conn)
    for row in conn.execute("SELECT id, next_action, next_action_date FROM jobs WHERE status = 'offer' AND joined_to IS NULL "
                            "AND offer_terms IS NOT NULL").fetchall():
        if not (row["next_action"] or row["next_action_date"]) or interviews.step_over(conn, row["id"]):
            follow_answer(conn, row["id"])
    conn.commit()


def _day_of(raw: Any) -> date | None:
    try:
        return date.fromisoformat(raw or "")
    except (TypeError, ValueError):
        return None


def starts(row) -> date | None:
    """The day a job's row says you'd start, or None when its terms give none."""
    return _day_of((read(row) or {}).get("start"))


def answer_day(job: dict[str, Any]) -> date | None:
    """The day an offer needs your answer by, from its terms, as the state has them. Its next step can hold that day too, and
    one you moved nearer yourself counts. None for a job that isn't an offer still open, or has no day written down."""
    day = _day_of((job["offer_terms"] or {}).get("answer_by")) if job["status"] == "offer" else None
    step = _day_of(job["next_action_date"]) if job["next_action"] == ANSWER_STEP else None
    return min(day, step) if day and step else day


def only_answer(job: dict[str, Any]) -> bool:
    """Whether an offer's answer-by day is all it has coming besides its rounds: no next step of your own with a day."""
    return bool(answer_day(job)) and (job["next_action"] == ANSWER_STEP or not job["next_action_date"] or job["round_step"])


def answer_orders(jobs: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """A to-do item for each offer's answer-by day, whatever else is booked with that employer (#894): Upcoming within a
    week, urgent the day before, and Act now from the day itself until you answer. It opens at the offer's terms."""
    found = []
    for job in jobs:
        day = answer_day(job)
        if day is None or (ahead := (day - today).days) > interviews.UPCOMING_DAYS:
            continue
        found.append({"rank": TODO_URGENT if ahead <= 1 else TODO_ROUND, "kind": "Upcoming" if ahead > 0 else "Act now", "job_id": job["id"],
                      "text": f"{job['company']}: {job['title']}", "detail": f"{interviews.day_words(day, today)}. {ANSWER_STEP}.",
                      "drawer": "overview", "focus": "terms"})
    return found


def save(conn, job_id: int, raw: Any, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Write down an offer's terms, replacing any written before, and log them in its timeline. The answer-by date
    then sets the next step, as `follow_answer` says. Returns the terms as kept."""
    job = get_job(conn, job_id)
    if job["status"] not in ("offer", ACCEPTED):
        raise ValueError("Terms are kept for an offer. Log the offer first, with Offer on the job's panel.")
    terms = clean(raw, pay.settings(cfg)["currency"])
    before = (read(job) or {}).get("answer_by")
    conn.execute("UPDATE jobs SET offer_terms = ? WHERE id = ?", (json.dumps(terms) if terms else None, job_id))
    follow_answer(conn, job_id, before)
    log_event(conn, job_id, "offer_terms", summary(terms))
    return terms


def accept(conn, job_id: int, note: str = "", follow_up_days: int = 7) -> None:
    """Take an offer. Only an offer can be taken, and not while another you took stands, and nothing else changes:
    `wrap_up` closes the rest when you say so."""
    if get_job(conn, job_id)["status"] != "offer":
        raise ValueError("Only an offer can be accepted. Log the offer first, with Offer on the job's panel.")
    taken = taken_now(conn)
    if taken:
        raise ValueError(f"You already took the offer from {taken['company']}. Reopen that one first if you're taking this one instead.")
    set_status(conn, job_id, ACCEPTED, note, follow_up_days)


def taken_now(conn) -> dict[str, Any] | None:
    """The offer you took, while the search it ended stands, as `standing` finds it in the database. Another can't be
    taken until it's reopened, from the dashboard or `pyrite status`."""
    return standing(conn.execute("SELECT id, company, status, status_changed_at, closed_out_at, applied_at FROM jobs WHERE joined_to IS NULL").fetchall())


def took_note(company: str) -> str:
    """The note each job that wrapping up closes gets, for its timeline and the Closed tab."""
    return f"Took the offer from {company}."


def wrap_up(conn, job_id: int, which: Any, follow_up_days: int = 7) -> int:
    """After taking the offer `job_id`, record withdrawing from every application still in play ("applications"), or
    passing on every draft not yet sent ("drafts"), each with a note naming the offer. Returns how many it closed.

    Recording a withdrawal tells no one: it's for after you've told them. A draft passed on this way can be put back
    with Undo pass, and an application with Reopen."""
    job = get_job(conn, job_id)
    if job["status"] != ACCEPTED:
        raise ValueError("Wrapping up comes after taking an offer, and this one isn't taken.")
    if which not in WRAP_UP:
        raise ValueError("Wrap up the applications still in play, or the drafts not sent.")
    statuses, to = WRAP_UP[which]
    marks = ", ".join("?" * len(statuses))
    ids = [row[0] for row in conn.execute(f"SELECT id FROM jobs WHERE status IN ({marks}) AND id != ? AND joined_to IS NULL ORDER BY id", (*statuses, job_id))]
    for other in ids:
        set_status(conn, other, to, took_note(job["company"]), follow_up_days)
    return len(ids)


def standing(jobs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The offer you took, if the search it ended still stands: the latest one taken, unless you've applied somewhere
    since, which starts a new search. None when there's none."""
    taken = [j for j in jobs if j["status"] == ACCEPTED]
    if not taken:
        return None
    latest = max(taken, key=lambda j: j["closed_out_at"] or j["status_changed_at"] or "")
    since = latest["closed_out_at"] or latest["status_changed_at"] or ""
    return None if any((j["applied_at"] or "") > since for j in jobs) else latest


def left(jobs: list[dict[str, Any]], taken: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """What's left to wrap up after taking an offer: the applications still in play and the drafts not yet sent."""
    return {which: [j for j in jobs if j["status"] in statuses and j["id"] != taken["id"]]
            for which, (statuses, _) in WRAP_UP.items()}


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def orders(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One to-do item while the offer you took stands and something is still open: it opens the Offer page."""
    taken = standing(jobs)
    if not taken:
        return []
    rest = left(jobs, taken)
    apps, drafts = len(rest["applications"]), len(rest["drafts"])
    if not apps and not drafts:
        return []
    parts = [_count(apps, "application is", "applications are") + " still in play" if apps else "",
             _count(drafts, "draft hasn't", "drafts haven't") + " been sent" if drafts else ""]
    said = " and ".join(part for part in parts if part)
    how = "Tell each employer you're withdrawing, then record it on the Offer page" if apps else "Pass on them on the Offer page"
    # Mail that may be from them may take the offer back, which is no time to withdraw from the rest.
    first = f"Read the mail from {taken['company']} first. " if taken.get("possible_reply") else ""
    return [{"rank": TODO_DUE, "kind": "Wrap up", "job_id": None, "tab": "pipeline/offer",
             "text": f"You took the offer from {taken['company']}", "detail": f"{first}{said[:1].upper()}{said[1:]}. {how}."}]
