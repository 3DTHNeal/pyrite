"""Putting the record right from the dashboard, as `pyrite status` and `profile/seed.toml` do from a terminal.

An application you made yourself, through a referral, a recruiter or a quick-apply button with a resume of your own, is
recorded on the day you give. It's an application like any other for the reply rate, the follow-up reminder and reply
detection, but no copy of what you sent is on record. A draft in the job's folder isn't frozen as if it had gone, but like a
sent one's, it can't be refreshed or edited from the dashboard any more.
"""
import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from . import interviews, store, words
from .store import ACTIVE, STATUSES, TAILOR_REQUESTED, get_job, log_event, now, set_status, shorten

# What an earlier application can have come to, for the Add a posting form. Accepted is only ever an offer you take.
OUTCOMES = ("applied", "responded", "interviewing", "offer", "rejected", "ghosted", "withdrawn")
NO_COPY = "Applied without a draft from Pyrite, so no copy of what you sent is on record."


# The furthest back a day applied goes, in years: room enough for an earlier application and its outcome, where a
# year mistyped in a date box, such as 1900, would say "No reply in 46365 days".
OLDEST_YEARS = 5


def oldest_day(today: date) -> date:
    """The same day OLDEST_YEARS ago, or February 28th for the 29th."""
    year = today.year - OLDEST_YEARS
    return today.replace(year=year, day=28) if (today.month, today.day) == (2, 29) else today.replace(year=year)


def past_day(raw: str, label: str = "The day", then: str = "Record an application once you've sent it.") -> date:
    """A day given as YYYY-MM-DD that has come, today if empty, and no more than OLDEST_YEARS ago."""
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
        raise ValueError(f"{label} hasn't come yet. {then}")
    oldest = oldest_day(today)
    if day < oldest:
        raise ValueError(f"{label}, {day.isoformat()}, is more than five years ago. Check the year: the earliest it "
                         f"takes is {oldest.isoformat()}.")
    return day


class BeforeFound(ValueError):
    """A day applied from before Pyrite found the posting, which is a slip unless you say it isn't (#770)."""


def _asked(job, raw: str, anyway: Any) -> date:
    """The day you say you sent Pyrite's draft. It can't be one to come, nor, unless you've said so, one from before the
    posting was found, when there was no draft to send."""
    day, found = past_day(raw, "The day you applied"), store.local_day(job["first_seen"])
    if day < found and anyway is not True:
        raise BeforeFound(f"Pyrite found this posting on {found:%b} {found.day}, after the day you gave, {day:%b} {day.day}. "
                          "Nothing was recorded.")
    return day


def day_sent(job, raw: str, anyway: Any = None) -> date | None:
    """The day I applied records, as typed, or None to leave it to set_status (#770)."""
    if job["applied_at"] and raw:
        raise ValueError(f"This one is already on record as sent, on {store.day_applied(job)}. "
                         "Edit changes the day.")
    return _asked(job, raw, anyway) if raw else None


def day_moved(conn, job, status: str, raw: str) -> date:
    """The day `pyrite status --on` gives a move to `status` (#938): for the first applied as I applied has it, and for any
    other no day before the one you applied, or before the posting was found for one you never sent. Nor is it one before a
    reply, an interview or an offer the job keeps, since those came first."""
    if not raw.strip():
        raise ValueError("Give the day as YYYY-MM-DD.")
    if status == "applied":
        day = day_sent(job, raw)
        assert day  # Only an empty one gives none.
        return day
    day = past_day(raw, "The day you gave", "Record it once it has.")
    if job["applied_at"] and day < (applied := store.day_applied(job)):
        raise ValueError(f"The day you gave, {day:%b} {day.day}, is before the day you applied, {applied:%b} {applied.day}.")
    if not job["applied_at"] and day < (found := store.local_day(job["first_seen"])):
        raise ValueError(f"Pyrite found this posting on {found:%b} {found.day}, after the day you gave, {day:%b} {day.day}.")
    for what, then in _came_first(conn, job, status, day):
        if day < then:
            raise ValueError(f"The day you gave, {day:%b} {day.day}, is before {what} on record, {then:%b} {then.day}.")
    return day


def _came_first(conn, job, status: str, day: date) -> list[tuple[str, date]]:
    """What came to a job before it was moved to `status` on `day`, each with its own day: a reply, an interview or an offer of an
    earlier stage, or any of them for a job that closes. And an interview it had, but for one that closing it then called off."""
    from . import recorded_twice  # which imports modules that import this one
    undone = store.undone_milestones(job["status"], status)
    called = {"response_at": "the reply", "interview_at": "the interview", "offer_at": "the offer"}
    came = [(called[stamp], store.local_day(at)) for stamp, stage in store.MILESTONES
            if stamp not in undone and (status not in ACTIVE or ACTIVE.index(stage) < ACTIVE.index(status))
            and (at := recorded_twice.own_stamp(conn, job, stamp)) and at != job["applied_at"]]
    if status not in ACTIVE:
        closed = {**dict(job), "status": status, "closed_out_at": store.noon(day), "closed_out_day": day.isoformat(), "log": interviews.of_job(conn, job["id"])}
        came += [("the interview", date.fromisoformat(row["at"][:10])) for row in interviews.rounds(conn, job["id"])
                 if row["kind"] != "take_home" and interviews.round_state({**closed, **dict(row)}, datetime.now()) == interviews.HELD]
    return came


def move_day_applied(conn, job, raw: str, anyway: Any, follow_up_days: int = 7) -> str | None:
    """Put the day an application was sent right. What was dated by it alone goes with it: its timeline line, its
    follow-up, its being off the work search record, and for an earlier application, whose outcome has no day of its own, the day that came. Undo puts it all
    back. Answers the timeline line, or None when that's the day already on record."""
    from . import recorded_twice, worksearch  # which import modules that import this one
    was = job["applied_at"]
    if not was:
        raise ValueError("This one hasn't been sent, so it has no day to change.")
    if not raw:
        raise ValueError("The day you applied can't be empty.")
    # With no draft kept as sent, it's one of your own, which may well have gone before Pyrite found the posting.
    day, old = _asked(job, raw, anyway if job["sent_files"] else True), store.day_applied(job)
    if day == old:
        return None
    for key, what in (("response_at", "the reply"), ("closed_out_at", "the day it closed")):
        at = recorded_twice.own_stamp(conn, job, key) if key == "response_at" else job[key]
        if at and at != was and day > (then := store.local_day(at)):
            raise ValueError(f"The day you applied can't be after {what} on record, {then:%b} {then.day}.")
    before = before_change(conn, job["id"])
    ts = now() if day == datetime.now().astimezone().date() else store.noon(day)
    if job["ready_at"] and store.local_day(job["ready_at"]) == day:
        ts = max(ts, job["ready_at"])
    changes = {key: ts for key in ("applied_at", *OUTCOME_STAMPS) if job[key] == was}
    changes |= {store.DAY_OF[key]: day.isoformat() for key in changes if key in store.DAY_OF}
    if job["next_action"] == "Follow up" and job["next_action_date"] == (old + timedelta(days=follow_up_days)).isoformat():
        changes["next_action_date"] = (day + timedelta(days=follow_up_days)).isoformat()
    # A timeline line written by the same press, which may have crossed into the next second.
    at = datetime.fromisoformat(was)
    marks = ",".join("?" * len(STATUSES))
    moved = [[row["id"], row["ts"]] for row in conn.execute(
                 f"SELECT id, ts FROM events WHERE job_id = ? AND kind IN ({marks})", (job["id"], *STATUSES))
             if abs(datetime.fromisoformat(row["ts"]) - at) <= timedelta(seconds=5)]
    conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in changes)} WHERE id = ?", (*changes.values(), job["id"]))
    conn.executemany("UPDATE events SET ts = ? WHERE id = ?", [(ts, number) for number, _ in moved])
    store.read_mail_back(conn, day)
    worksearch.redated(conn, job["id"], old, day)
    line = f"Applied on: {old} → {day}"
    keep_undo(conn, job["id"], {**before, "moved": moved, "undone": f"Applied on: {day} → {old}, undone"})
    return line


def record_applied(conn, job_id: int, on: str, note: str, follow_up_days: int = 7) -> None:
    """Record an application sent outside Pyrite on the day `on` (today if empty), as `pyrite status <id> applied` does,
    but with that day's date and without freezing the folder, whose draft isn't what went."""
    job = get_job(conn, job_id)
    if job["applied_at"]:
        raise ValueError(f"This one is already on record as sent, on {store.day_applied(job)}.")
    day = past_day(on)
    today = datetime.now().astimezone().date()
    applied_at = now() if day == today else store.noon(day)
    # Stamped first, so set_status keeps this day and sees the job as sent already, which leaves the folder alone.
    conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ? WHERE id = ?", (applied_at, day.isoformat(), job_id))
    set_status(conn, job_id, "applied", " ".join(part for part in (NO_COPY, note.strip()) if part), follow_up_days)
    remind = (day + timedelta(days=follow_up_days)).isoformat()
    conn.execute("UPDATE jobs SET status_changed_at = ?, next_action_date = ? WHERE id = ?", (applied_at, remind, job_id))
    store.read_mail_back(conn, day)
    store.first_sent(conn, job_id)
    # The timeline line goes on the day you applied too, so it reads in order with what came after.
    conn.execute("UPDATE events SET ts = ? WHERE id = (SELECT MAX(id) FROM events WHERE job_id = ? AND kind = 'applied')", (applied_at, job_id))


# The stamps an outcome sets, which for an earlier application go on the day it was sent, the only day on record: today
# would put an interview that happened months ago on this week's work search record.
OUTCOME_STAMPS = ("status_changed_at", "response_at", "interview_at", "offer_at", "closed_out_at")


def record_outcome(conn, job_id: int, outcome: str, follow_up_days: int = 7) -> None:
    """What an earlier application came to, set after `record_applied`, dated the day it was sent."""
    if outcome not in OUTCOMES:
        raise ValueError(f"Unknown outcome {outcome!r}. Pick one of the outcomes listed.")
    if outcome == "applied":
        return
    before = get_job(conn, job_id)
    set_status(conn, job_id, outcome, "An earlier application, added by you", follow_up_days)
    after = get_job(conn, job_id)
    moved = [key for key in OUTCOME_STAMPS if after[key] and after[key] != before[key]]
    if moved:
        conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in moved)} WHERE id = ?",
                     (*[before["applied_at"]] * len(moved), job_id))
    conn.execute("UPDATE events SET ts = ? WHERE id = (SELECT MAX(id) FROM events WHERE job_id = ?)", (before["applied_at"], job_id))



def readd_applied(conn, job_id: int, on: str, outcome: str, follow_up_days: int = 7) -> str:
    """A posting already tracked, added again as already applied on the day `on` with what came of it (#315). Answers
    what that did: "recorded", "moved" or "kept".

    It's a new application only once the job was taken away entirely, or for the same application to a new posting,
    and both of those add a job of their own. Here the job is still on record, so this is the one application: on a
    job never sent, it's recorded, as I applied without a draft and Add a posting record one. On a job already sent
    and since closed, as by Withdrawn while the application was still live, that application is put back, with the day
    it was sent kept, rather than a second one recorded. One still going, or an offer you took, is left as it is, and
    so is the employer's rejection: that came from them, not from closing the job in Pyrite, so it stands whatever
    outcome comes with this (#371), and the job's own buttons change it if it's wrong."""
    job = get_job(conn, job_id)
    if not job["applied_at"]:
        record_applied(conn, job_id, on, "", follow_up_days)
        record_outcome(conn, job_id, outcome or "applied", follow_up_days)
        return "recorded"
    if outcome and outcome not in OUTCOMES:
        raise ValueError(f"Unknown outcome {outcome!r}. Pick one of the outcomes listed.")
    target = outcome or "applied"
    if job["status"] in ACTIVE or job["status"] in ("accepted", "rejected") or job["status"] == target:
        return "kept"
    set_status(conn, job_id, target, f"Added again as already applied: one application, sent "
               f"{store.day_applied(job)}, put back from {words.status_name(job['status'])} rather than a second one.",
               follow_up_days)
    # What it reached on the way goes on the day it was sent, as for an earlier application added, not on today.
    after = get_job(conn, job_id)
    moved = [key for key in OUTCOME_STAMPS[1:] if after[key] and after[key] != job[key]]
    if moved:
        conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in moved)} WHERE id = ?",
                     (*[job["applied_at"]] * len(moved), job_id))
    return "moved"


# ---- Correcting a posting (#158) ----

# What Edit changes, with the name its timeline line gives it. A board's posting takes only what the board left out.
EDITABLE = {"company": "Company", "title": "Title", "location": "Location", "url": "Link", "description": "Description",
            "comp": "Pay", "closes_on": "Closing date"}
# The day you applied, which Edit changes on any application, as the page has it (#770).
APPLIED_ON = "applied_on"
ADDED_BY_YOU = ("manual", "seed")
MAX_NAME = 200
MAX_LINK = 2000
MAX_DESCRIPTION = 200_000
MAX_PAY = 200
# Fields whose change can move the score, so the job is scored again.
SCORED = ("company", "title", "location", "description", "url")


def added_by_you(job) -> bool:
    return job["source_key"] in ADDED_BY_YOU


def _clean(field: str, value: Any) -> str | None:
    if not isinstance(value, str):
        raise ValueError(f"{EDITABLE[field]} should be text.")
    value = value.strip() if field != "description" else value.strip("\n")
    if field in ("company", "title") and not value:
        raise ValueError(f"{EDITABLE[field]} can't be empty.")
    limit = {"url": MAX_LINK, "description": MAX_DESCRIPTION, "comp": MAX_PAY}.get(field, MAX_NAME)
    if len(value) > limit:
        raise ValueError(f"{EDITABLE[field]} is over {limit:,} characters.")
    if field == "closes_on":
        if not value:
            return None
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{value} isn't a date. Give it as YYYY-MM-DD.") from None
    return value


def written_in(conn, job_id: int, label: str) -> bool:
    """Whether you've changed this part of a job, by its name in EDITABLE."""
    return conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'edited' AND detail LIKE ?", (job_id, f"{label}:%")).fetchone() is not None


def pay_is_yours(conn, job) -> bool:
    """Whether a board's posting's pay is missing, or is what you wrote in for it, which you can change again."""
    return not job["comp"] or written_in(conn, job["id"], EDITABLE["comp"])


def text_is_yours(conn, job) -> bool:
    """Whether a board's posting came with no text, or with text that holds no job, as its draft's verdict says, or has what
    you pasted in for it, which you can change again (#808)."""
    return not (job["description"] or "").strip() or bool(json.loads(job["check_result"] or "{}").get("no_posting")) or written_in(
        conn, job["id"], EDITABLE["description"])


def edit(conn, job_id: int, fields: dict[str, Any], cfg: dict[str, Any], anyway: Any = None) -> list[str]:
    """Change what a job is: on one you added, any of EDITABLE; on a board's, only its closing date, and its pay or its
    text when the posting gave none; and on any you've sent, the day you applied. One that can move the score has the job
    scored again, so text pasted into a posting that came with none gives it its place in line (#808). Each change goes in
    the timeline. Answers the timeline lines, none if nothing changed."""
    from . import postings  # Here, since postings records what it adds through this module.
    from . import score as scoring

    job = get_job(conn, job_id)
    fields = {**fields}
    day = fields.pop(APPLIED_ON, None)
    if day is not None and not isinstance(day, str):
        raise ValueError("The day you applied should be text.")
    unknown = sorted(set(fields) - set(EDITABLE))
    if unknown:
        raise ValueError(f"{', '.join(unknown)} can't be changed here.")
    changes: dict[str, Any] = {}
    for field, raw in fields.items():
        value = _clean(field, raw)
        if (job[field] or None) == (value or None):
            continue
        if not added_by_you(job) and not (field == "closes_on" or (field == "comp" and pay_is_yours(conn, job))
                                              or (field == "description" and text_is_yours(conn, job))):
            raise ValueError(f"{EDITABLE[field]} comes from the board's posting, so it can't be changed here. "
                             "A board's posting takes only what the board left out, such as a closing date.")
        if field == "url" and value:
            safe = postings.safe_url(value)
            if not safe:
                raise ValueError("The link isn't a web address. Give one that starts with https://.")
            value = safe
            taken = postings.tracked_by_url(conn, value)
            if taken and taken["id"] != job_id:
                raise ValueError(f"That link is already job {taken['id']}, {taken['company']}: {taken['title']}.")
        changes[field] = value
    # First, so a day that's refused leaves the rest as it was too.
    redated = move_day_applied(conn, job, day, anyway, cfg["run"]["follow_up_days"]) if day is not None else None
    lines = [redated] if redated else []
    if redated:
        log_event(conn, job_id, "edited", redated)
    if not changes:
        return lines
    if any(field in changes for field in SCORED):
        merged = {key: changes.get(key, job[key]) or "" for key in SCORED}
        verdict = scoring.evaluate(merged["title"], merged["location"], job["workplace"] or "", merged["description"], cfg,
                                   merged["company"], added=True, link=merged["url"])
        if not verdict.track and not added_by_you(job):  # One near home may be kept for what it asks for.
            kept = scoring.evaluate(merged["title"], merged["location"], job["workplace"] or "", merged["description"], cfg,
                                    merged["company"], link=merged["url"])
            verdict = kept if kept.keep else verdict
        # A board's posting whose title or place your settings no longer take keeps its score until a rescore.
        moved = verdict.location_kind == scoring.ELSEWHERE != job["location_kind"]
        if added_by_you(job) or (verdict.track and not moved):
            changes.update(score=verdict.score, score_reasons=json.dumps(verdict.reasons), track=verdict.track or scoring.ADDED_TRACK,
                           flags=json.dumps(verdict.flags), location_kind=verdict.location_kind)
    conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in changes)} WHERE id = ?", (*changes.values(), job_id))
    if changes.get("description") and job["app_folder"] and not job["applied_at"] and (store.ROOT / job["app_folder"]).is_dir():
        from . import pipeline  # Here, since it works through this module.
        # A run writes from the copy in the job's folder, so it's of the text as it is now.
        pipeline.write_posting(store.ROOT / job["app_folder"], get_job(conn, job_id))
    for field, label in EDITABLE.items():
        if field not in changes:
            continue
        was, now_ = job[field] or "", changes[field] or ""
        if field == "description":
            line = f"Description: {len(was):,} characters → {len(now_):,}"
        else:
            line = f"{label}: {shorten(was, 80) or 'none'} → {shorten(now_, 80) or 'none'}"
        log_event(conn, job_id, "edited", line)
        lines.append(line)
    if job["source_key"] == "manual" and changes.keys() & {"company", "title", "location", "url"}:
        from . import discover  # Here, since a board check works through this module.
        # It may be a listing the filters left out by what it says now, as it may when it's added.
        discover.meet_again(conn, *(str(changes.get(key, job[key]) or "") for key in ("company", "title", "location", "url")))
    if "company" in changes:
        from . import companies  # Here, since companies reads its days through this module.
        companies.renamed(conn, job_id, job["company"], changes["company"])
    return lines


def remove(conn, job_id: int) -> None:
    """Take away a job you added that has no folder, such as one added twice, or added as applied by mistake. Its
    timeline, rounds and people go with it; the cost of any run on it stays in the usage numbers. One with a folder
    has Pyrite's drafts, and once sent, the record of what went, so it stays."""
    job = get_job(conn, job_id)
    if not added_by_you(job):
        raise ValueError("Only a posting you added can be removed. A board's posting would only come back on the next check: pass on it instead.")
    if job["app_folder"]:
        raise ValueError("This one has an application folder, so it can't be removed from here. Pass on it instead.")
    from . import recorded_twice  # Here, since it's built on modules that read this one.
    recorded_twice.removing(conn, job_id)
    # Its activities come off the work search record with it, so nothing there is left taken off for a job that's gone.
    outreach = [f"outreach-{row[0]}" for row in conn.execute("SELECT id FROM events WHERE job_id = ? AND kind = ?", (job_id, store.REACHED_OUT))]
    # A day another job's round shares at the same employer stays off, though.
    interviews.release_rounds(conn, [row[0] for row in conn.execute("SELECT id FROM rounds WHERE job_id = ?", (job_id,))])
    for name in (f"applied-{job_id}", f"interview-{job_id}", *outreach):
        conn.execute("DELETE FROM work_search_off WHERE activity = ?", (name,))
    conn.execute("UPDATE claude_runs SET job_id = NULL WHERE job_id = ?", (job_id,))
    conn.execute("UPDATE mail_alerts SET job_id = NULL WHERE job_id = ?", (job_id,))
    for table in ("events", "listings", "rounds", "people"):
        conn.execute(f"DELETE FROM {table} WHERE job_id = ?", (job_id,))
    store.forget_job(conn, job_id)
    conn.execute("DELETE FROM meta WHERE key IN (?, ?, ?)",
                 (f"round_step:{job_id}", f"{interviews.REMOVED}{job_id}", f"{interviews.REMINDER}{job_id}"))


# ---- A posting that's gone ----

# How a job closed because its posting is gone says so: by you, from the dashboard, or by a board check that found its
# link dead. Neither is a pass: it says nothing about whether you want the job, so the job comes back if the posting does.
SAID_GONE = "You found its posting gone."
LINK_GONE = "Its link is dead: the site says the page is gone"
# Jobs either can close: any you haven't sent. An employer often takes a posting down while it's still interviewing.
NOT_SENT = ("new", "shortlisted", "needs_fix", "ready")


def decisions(conn, job_id: int) -> list[str]:
    """Every status logged for a job, the latest first, but for the closes that only said its posting was gone: those
    decide nothing about the job, so it stood where it did before them."""
    return [row["kind"] for row in conn.execute(
        f"SELECT kind, detail FROM events WHERE job_id = ? AND kind IN ({','.join('?' * len(STATUSES))}) ORDER BY id DESC", (job_id, *STATUSES))
            if not (row["kind"] == "closed" and (row["detail"] or "").startswith(SAID_GONE))]


def posting_gone(conn, job_id: int, note: str = "") -> None:
    """Close a job you haven't sent because its posting is gone, without passing on it."""
    job = get_job(conn, job_id)
    said = conn.execute(f"SELECT detail FROM events WHERE job_id = ? AND kind IN ({','.join('?' * len(STATUSES))}) ORDER BY id DESC LIMIT 1",
                        (job_id, *STATUSES)).fetchone()
    if job["status"] == "closed" and said and (said["detail"] or "").startswith(SAID_GONE):
        return  # A second press, or a stale tab.
    if job["applied_at"]:
        raise ValueError("You sent this one, so it stays open: a posting often comes down while they're still interviewing. "
                         "Use Ghosted or Withdraw if it's over.")
    if job["status"] not in NOT_SENT:
        raise ValueError("Only a prospect or a draft you haven't sent can be closed because its posting is gone.")
    set_status(conn, job_id, "closed", f"{SAID_GONE} {note.strip()}".strip())
    mark_gone(conn, job, store.BY_YOU)
    conn.execute("UPDATE jobs SET posting_closed_at = COALESCE(posting_closed_at, ?) WHERE id = ?", (now(), job_id))


def mark_gone(conn, job, by: str, at: str = "") -> None:
    """Mark the listing a job follows as gone, on the word of `by`, as of `at` or now. One you added has none
    until then, since no board lists it."""
    ts, listing = at or now(), (job["source_key"], job["source_id"])
    store.record_listing(conn, job["id"], *listing, job["location"] or "", job["posted_at"], job["first_seen"], job["url"], job["workplace"])
    conn.execute("UPDATE listings SET gone_by = ?, closed_at = COALESCE(closed_at, ?) WHERE source_key = ? AND source_id = ? AND job_id = ?",
                 (by, ts, *listing, job["id"]))


# ---- Undo and back a stage (#158) ----

# What a status button can change on the job itself, put back as it was by Undo.
UNDO_FIELDS = ("status", "status_changed_at", "ready_at", "applied_at", "response_at", "interview_at", "offer_at",
               "closed_out_at", *store.DAY_OF.values(), "next_action", "next_action_date", "sent_files", "priority",
               "left_out", "kept_anyway")
# How long after a change Undo still takes it back. The page offers it for ten seconds, and I applied's on the job's panel for
# as long as this (undo_takes_applied).
UNDO_MINUTES = 10
# Events a status button writes, which Undo takes away with the change, so it leaves the numbers and the work search
# record as if it never happened.
UNDONE_KINDS = (*STATUSES, "sent_copy", TAILOR_REQUESTED, "next_action", store.KEPT_ANYWAY)
UNDONE = "undone"


def before_change(conn, job_id: int) -> dict[str, Any]:
    """The job as a status button found it, to keep for Undo once the button has changed it."""
    job = get_job(conn, job_id)
    last = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    kept = {"fields": {key: job[key] for key in UNDO_FIELDS}, "event": last, "at": now(), "down": _marks(conn, job)}
    # What's in sent/ already, such as a copy made by hand, which Undo of I applied must leave as it was.
    return kept if job["applied_at"] else {**kept, "sent": store.sent_before(job)}


def _marks(conn, job) -> dict[str, Any]:
    """Whether a job's posting is marked down, and each of its listings, as Undo puts them back."""
    rows = conn.execute("SELECT source_key, source_id, closed_at, gone_by FROM listings WHERE job_id = ? ORDER BY source_key, source_id", (job["id"],))
    return {"job": job["posting_closed_at"], "listings": [list(row) for row in rows]}


def keep_undo(conn, job_id: int, before: dict[str, Any]) -> int | None:
    """Keep what `before_change` saw, if the button changed the job, along with the status it left it at. Answers which
    move it was, for Undo to name (`last_move`), or None where nothing moved."""
    job = get_job(conn, job_id)
    if all(job[key] == value for key, value in before["fields"].items()):
        # Nothing moved, as when a stale second tab presses what the first already did, so the last change is still
        # the one Undo takes back, and the tab that made it can still undo it.
        return None
    after = {key: job[key] for key in UNDO_FIELDS}
    before = {**before}
    # Kept only where the button changed them, as Posting is gone and Reopen do: a board check marks a posting down too,
    # and Undo of anything else must leave that as it is.
    if before.get("down") == _marks(conn, job):
        before.pop("down", None)
    had = before.pop("sent", None)
    if had and job["sent_files"]:
        before["sent"] = store.sent_after(job, had)
    conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (json.dumps({**before, "after": after, "to": job["status"]}), job_id))
    return int(before["event"])


def last_move(job) -> int | None:
    """Which move Undo would take back: the timeline's last line before it, which no other move of a job has."""
    kept = _kept(job)
    return int(kept["event"]) if kept else None


def _kept(job) -> dict[str, Any] | None:
    """What `keep_undo` kept for this job, or None."""
    try:
        kept = json.loads(job["undo"] or "null")
    except ValueError:
        return None
    return kept if isinstance(kept, dict) else None


def _moved_since(job, kept: dict[str, Any]) -> bool:
    return bool(kept.get("over")) or any(job[key] != value for key, value in (kept.get("after") or {"status": kept.get("to")}).items())


def _too_long_ago(kept: dict[str, Any]) -> bool:
    at = datetime.fromisoformat(kept["at"])
    return datetime.now(at.tzinfo) - at > timedelta(minutes=UNDO_MINUTES)


def add_round(conn, job_id: int, fields: dict[str, Any]) -> None:
    """Add an interview round. The day given right after Interview is part of that move, so its Undo takes back both
    (#867). One more ends that Undo, since the message offering it names the first alone."""
    job = get_job(conn, job_id)
    kept = _kept(job)
    # A change kept at Interviewing that moved it nowhere, such as another day applied, is no move for the round to go with.
    if not kept or kept.get("to") != "interviewing" or kept["fields"].get("status") == "interviewing" or _moved_since(job, kept) or _too_long_ago(kept):
        interviews.add_round(conn, job_id, fields)
        return
    if kept.get("rounds"):
        interviews.add_round(conn, job_id, fields)
        conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (json.dumps({**kept, "over": True}), job_id))
        return
    kept["round_step"] = store.get_meta(conn, f"round_step:{job_id}")
    number = interviews.add_round(conn, job_id, fields)
    job = get_job(conn, job_id)
    row = conn.execute("SELECT * FROM rounds WHERE id = ?", (number,)).fetchone()
    kept["rounds"] = [dict(row)]
    kept["after"] = {key: job[key] for key in UNDO_FIELDS}
    conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (json.dumps(kept), job_id))


def undo_takes_round(job) -> int | None:
    """The round Undo would take off with the job's last move, or None, so the page offers and names only what it does."""
    kept = _kept(job)
    if not kept or not kept.get("rounds") or _moved_since(job, kept) or _too_long_ago(kept):
        return None
    return int(kept["rounds"][-1]["id"])


def undo_takes_applied(conn, job) -> bool:
    """Whether the job's last move was I applied and Undo still takes it back, so its panel offers that for as long."""
    kept = _kept(job)
    return bool(job["applied_at"] and kept and not kept["fields"].get("applied_at") and not _moved_since(job, kept)
                and not _too_long_ago(kept) and not _met(conn, job["id"]))


def _met(conn, job_id: int) -> bool:
    """Whether an application has interview rounds or people on it, so it can't be unsent."""
    return bool(conn.execute("SELECT 1 FROM rounds WHERE job_id = ? UNION SELECT 1 FROM people WHERE job_id = ?", (job_id, job_id)).fetchone())


def _drop_rounds(conn, job_id: int, kept: dict[str, Any]) -> None:
    """Take off the rounds added with a move that's being undone, their timeline lines and the step they set."""
    numbers = [row["id"] for row in kept["rounds"]]
    interviews.release_rounds(conn, numbers)
    conn.executemany("DELETE FROM rounds WHERE id = ?", [(number,) for number in numbers])
    conn.execute("DELETE FROM events WHERE job_id = ? AND id > ? AND kind = 'round_added'", (job_id, kept["event"]))
    conn.execute("DELETE FROM meta WHERE key = ?", (f"round_step:{job_id}",))
    if kept.get("round_step") is not None:
        store.set_meta(conn, f"round_step:{job_id}", kept["round_step"])


def _instead(job) -> str:
    """The button that moves a job Undo won't, said after why, or nothing for one that has neither."""
    if job["status"] in AFTER_REPLY:
        return " Use Back a stage to move it."
    return "" if job["status"] in (*store.ACTIVE, "passed") else " Use Reopen to move it."


def undo(conn, job_id: int, move: int | None = None) -> str:
    """Take back the last status button's change, if nothing has moved the job since and it was a few minutes ago at
    most. `move` is the one the page offered to take back, so one another window made since stays, with its own Undo.
    Answers the status it went back to. Undo of I applied commits, since only then can its copies go."""
    job = get_job(conn, job_id)
    kept = _kept(job)
    if kept is None:
        raise ValueError(f"Nothing to undo on this job.{_instead(job)}")
    if move is not None and move != last_move(job):
        raise ValueError(f"This job has changed since, so that can't be undone.{_instead(job)}")
    # A round added with the move that has notes or another time by now holds words of yours, so it isn't taken off.
    added = kept.get("rounds") or []
    if _moved_since(job, kept) or any(row not in interviews.rounds(conn, job_id) for row in added):
        conn.execute("UPDATE jobs SET undo = NULL WHERE id = ?", (job_id,))
        raise ValueError(f"This job has changed since, so that can't be undone.{_instead(job)}")
    if _too_long_ago(kept):
        conn.execute("UPDATE jobs SET undo = NULL WHERE id = ?", (job_id,))
        raise ValueError(f"That was too long ago to undo.{_instead(job)}")
    # One kept by the version before an update may lack a field that this one has, which then stays as it is.
    fields = {key: kept["fields"].get(key, job[key]) for key in UNDO_FIELDS}
    for stamp, day in store.DAY_OF.items():
        if day not in kept["fields"] and fields[stamp] != job[stamp]:
            fields[day] = store.local_day(fields[stamp]).isoformat() if fields[stamp] else None
    if job["applied_at"] and not fields["applied_at"] and _met(conn, job_id):
        raise ValueError("This application has interview rounds or people on it now, so it can't be unsent. Take those off first.")
    if added:
        _drop_rounds(conn, job_id, kept)
    conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in UNDO_FIELDS)}, undo = NULL WHERE id = ?",
                 (*fields.values(), job_id))
    if job["applied_at"]:
        from . import worksearch  # Here, since it's built on modules that read this one.
        # Unsent, it's no application you took off the record, so one you record later, on that day too, is on it.
        worksearch.redated(conn, job_id, store.day_applied(job), store.day_applied(get_job(conn, job_id)) if fields["applied_at"] else None)
    if "down" in kept:
        conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (kept["down"]["job"], job_id))
        conn.executemany("UPDATE listings SET closed_at = ?, gone_by = ? WHERE source_key = ? AND source_id = ? AND job_id = ?",
                         [(closed_at, by, key, source_id, job_id) for key, source_id, closed_at, by in kept["down"]["listings"]])
        # Posting is gone gives a job you added the one listing it has, so that goes with it.
        had = [row[:2] for row in kept["down"]["listings"]]
        conn.executemany("DELETE FROM listings WHERE source_key = ? AND source_id = ?",
                         [(key, source_id) for key, source_id, _, by in _marks(conn, job)["listings"]
                          if by in (store.BY_YOU, store.BY_LINK) and [key, source_id] not in had])
    marks = ",".join("?" * len(UNDONE_KINDS))
    conn.execute(f"DELETE FROM events WHERE job_id = ? AND id > ? AND kind IN ({marks})", (job_id, kept["event"], *UNDONE_KINDS))
    # The encouragement logged with a rejection goes with it. A sign logged by itself since stays.
    conn.execute("DELETE FROM company_signs WHERE job_id = ? AND event_id > ?", (job_id, kept["event"]))
    conn.executemany("UPDATE events SET ts = ? WHERE id = ? AND job_id = ?", [(ts, number, job_id) for number, ts in kept.get("moved") or []])
    was, to = words.status_name(str(fields["status"])), words.status_name(kept["to"])
    log_event(conn, job_id, UNDONE, kept.get("undone") or (f"Undid the move to {to}, back to {was}" if was != to else "Undid the last change"))
    from . import discover  # Here, since discover reads this module.
    discover.score_returned(conn, job_id)
    copies = kept.get("sent")
    if not fields["sent_files"] and job["sent_files"] and job["app_folder"] and copies:
        _take_back(conn, job, copies)
    return str(fields["status"])


def _take_back(conn, job, copies: dict[str, Any]) -> None:
    """Delete the copies I applied made, once it's on record that nothing went (#701). While a job is on record as sent they
    may be the only copy of what was: a stop before the commit leaves both, and one after it leaves a copy with nothing on
    record, which the job says it has (store.kept_copy)."""
    conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")  # So I applied, pressed again meanwhile, can't be recording these files.
        if not get_job(conn, job["id"])["applied_at"]:
            store.take_back_sent(job, copies["put"], copies["aside"])
    except sqlite3.OperationalError:
        pass  # The database is busy or its disk is full. It's undone, and the copy stays.
    finally:
        conn.rollback()  # Nothing was written: this only lets go.


# The stages after hearing back, each with the one before it, for a job moved forward by mistake.
AFTER_REPLY = ("responded", "interviewing", "offer")


def back_a_stage(conn, job_id: int, follow_up_days: int = 7) -> str:
    """Move a job back to the stage it was at before, as the timeline has it, or the stage before its own. Only from
    Replied, Interviewing or Offer: before that, a sent job stays sent, and a closed one has Reopen."""
    job = get_job(conn, job_id)
    if job["status"] not in AFTER_REPLY:
        raise ValueError("Only a job that has heard back can go back a stage. A closed one has Reopen.")
    here = ACTIVE.index(job["status"])
    earlier = ("applied", *AFTER_REPLY)
    to = ACTIVE[here - 1]
    for (kind,) in conn.execute("SELECT kind FROM events WHERE job_id = ? ORDER BY id DESC", (job_id,)):
        if kind in earlier and ACTIVE.index(kind) < here:
            to = kind
            break
    set_status(conn, job_id, to, store.MOVED_BACK, follow_up_days)
    if job["next_action"]:
        # Applied sets the follow-up reminder, which mustn't replace a step you wrote or one a round set.
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (job["next_action"], job["next_action_date"], job_id))
    return to


# ---- Many at once (#184) ----

# Jobs Pass and Tailor take from the Prospects list's ticks, or from Pass on every posting from an employer. A draft
# ready to send is left out of the employer's: passing on one is a call to make by hand.
PASSABLE = ("new", "shortlisted", "needs_fix", "ready")
BY_EMPLOYER = ("new", "shortlisted", "needs_fix")
TAILORABLE = ("new", "shortlisted", "needs_fix", "passed", "closed")
MOST_AT_ONCE = 500


def employer_jobs(conn, company: str) -> list[int]:
    """The jobs from this employer, however its name is spelled, still waiting on a call from you: prospects and drafts not
    ready, none sent."""
    employer = interviews.employer_key(company)
    marks = ",".join("?" * len(BY_EMPLOYER))
    return [row["id"] for row in conn.execute(
        f"SELECT id, company FROM jobs WHERE status IN ({marks}) AND applied_at IS NULL ORDER BY id", BY_EMPLOYER)
        if interviews.employer_key(row["company"]) == employer]


def sent_not_passed(job) -> str | None:
    """Why a job can't be passed on once it's sent, or None. Passing is for one you never sent: a sent one is withdrawn, which
    leaves it an application on record, where a page from before it went would take it out of what you're waiting to hear on."""
    return f"was sent on {store.day_applied(job)}, so it can't be passed." if job["applied_at"] and job["status"] != "passed" else None


def why_not(job, action: str) -> str | None:
    """Why `action` can't be done to this job, or None when it can."""
    if action == "pass" and (job["status"] not in PASSABLE or job["applied_at"]):
        return "it isn't a prospect or a draft not sent"
    if action == "tailor" and (job["status"] not in TAILORABLE or job["applied_at"]):
        return "it was sent, or is ready to send"
    return None
