"""Putting the record right from the dashboard, as `pyrite status` and `profile/seed.toml` do from a terminal.

An application you made yourself, through a referral, a recruiter or a quick-apply button with a resume of your own, is
recorded on the day you give. It's an application like any other for the reply rate, the follow-up reminder and reply
detection, but no copy of what you sent is on record, and a draft in the job's folder isn't frozen as if it had gone.
"""
import re
from datetime import date, datetime, timedelta

from .store import get_job, now, set_status

# What an earlier application can have come to, for the Add a posting form. Accepted is only ever an offer you take.
OUTCOMES = ("applied", "responded", "interviewing", "offer", "rejected", "ghosted", "withdrawn")
NO_COPY = "Applied without a draft from Pyrite, so no copy of what you sent is on record."


def past_day(raw: str, label: str = "The day") -> date:
    """A day given as YYYY-MM-DD that has come, today if empty."""
    today = datetime.now().astimezone().date()
    if not raw:
        return today
    # The pattern first, since fromisoformat also takes forms such as 20260102 that the page never sends.
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            raise ValueError
        day = date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"{label} isn't a date. Give it as YYYY-MM-DD.") from None
    if day > today:
        raise ValueError(f"{label} hasn't come yet. Record an application once you've sent it.")
    return day


def record_applied(conn, job_id: int, on: str, note: str, follow_up_days: int = 7) -> None:
    """Record an application sent outside Pyrite on the day `on` (today if empty), as `pyrite status <id> applied` does,
    but with that day's date and without freezing the folder, whose draft isn't what went."""
    job = get_job(conn, job_id)
    if job["applied_at"]:
        raise ValueError(f"This one is already on record as sent, on {job['applied_at'][:10]}.")
    day = past_day(on)
    today = datetime.now().astimezone().date()
    # Only the day is known, and noon UTC falls on that same calendar day across the US, as `pyrite seed` has it.
    applied_at = now() if day == today else f"{day.isoformat()}T12:00:00+00:00"
    # Stamped first, so set_status keeps this day and sees the job as sent already, which leaves the folder alone.
    conn.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", (applied_at, job_id))
    set_status(conn, job_id, "applied", " ".join(part for part in (NO_COPY, note.strip()) if part), follow_up_days)
    remind = (day + timedelta(days=follow_up_days)).isoformat()
    conn.execute("UPDATE jobs SET status_changed_at = ?, next_action_date = ? WHERE id = ?", (applied_at, remind, job_id))


def record_outcome(conn, job_id: int, outcome: str, follow_up_days: int = 7) -> None:
    """What an earlier application came to, set after `record_applied`."""
    if outcome not in OUTCOMES:
        raise ValueError(f"Unknown outcome {outcome!r}. Pick one of the outcomes listed.")
    if outcome != "applied":
        set_status(conn, job_id, outcome, "An earlier application, added by you", follow_up_days)

